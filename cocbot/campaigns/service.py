"""Campaign service: the single place that enforces campaign roles.

Every public method takes the *acting* Discord user ID and checks that user's
current role in the campaign before reading or writing anything, so a
Keeper Console button checks permissions when it is clicked, not when the
panel was drawn. Non-members get the same "not found" answer whether or not
the campaign exists.

Current HP/MP/SAN/Luck are the investigator's own (one set, used everywhere, migration 108).
``campaign_investigators`` records who plays in a campaign; its hp/mp/san/luck columns are no longer read or
written. The campaign's writers (adjust, revert, ``/adjust``, Luck spends, Pulp actions) change the investigator's
columns and log the change in the campaign history.
"""
from __future__ import annotations

import dataclasses
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot import event_kinds as ek
from cocbot.event_kinds import PULP_RECOVER_LUCK as RECOVERY_EVENT, SAN_OUTSIDE_DAY
from cocbot.campaigns.creation import CreationCampaign, campaign_for_creation, choosable_campaigns, latest_rules
from cocbot.campaigns.rules import RAW_PROFILE, CampaignRules, RulesError, validate
from cocbot.rulesets import PULP, default_ruleset
from cocbot.characters.models import STATUS_DRAFT, STATUS_READY, Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import check_current, touch
from cocbot.errors import CharacterError, InvalidState, NotFound, ValidationError
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg, localize, render, skill_names, timestamp_boundary
from cocbot.db.one_tx import one_tx
from cocbot.characters.skill_bases import skill_bases
from cocbot.specializations import names_for

ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER = "keeper", "assistant", "player"
KEEPER_ROLES = (ROLE_KEEPER, ROLE_ASSISTANT)
RESOURCES = ("hp", "mp", "san", "luck")
# the most magic points a Keeper's change may set (Keeper Rulebook p. 176: points from outside may sit above
# a fifth of POW; three digits, as the adjust grammar reads them; the bot's own ceiling)
MP_CEILING = 999
LUCK_MAX = 99
QUIET_REF = 0       # ref_id of a `/keeper adjust quiet:` resource event (no real id is 0)
NON_INJURY_REF = -2  # HP spent or recalculated, not a new wound for treatment (TABLE_REF is -1)
MAX_CONDITIONS = 10
CONDITION_MAX_LEN = 40
REASON_MAX_LEN = 200
NAME_MAX_LEN = 80

# A zero-HP ruling may still own an MP payment or have set or removed marks.
# Only receipts with no sheet effects are independent of later changes.
RECEIPT_ONLY = f"""e.kind='{ek.HP_HIT}' AND COALESCE(e.mp_before, 0)=0 AND
    (e.old_value='ignore' OR (e.old_value='0' AND
        NOT EXISTS (SELECT 1 FROM campaign_conditions c WHERE c.state_source=e.event_id
                    AND c.campaign_id=e.campaign_id AND c.investigator_id=e.investigator_id) AND
        NOT EXISTS (SELECT 1 FROM campaign_events m WHERE m.kind='{ek.CONDITION_REMOVE}'
                    AND m.campaign_id=e.campaign_id AND m.investigator_id=e.investigator_id
                    AND m.new_value=CAST(e.event_id AS TEXT))))"""


class Forbidden(CharacterError):
    """The user is in the campaign but their role does not allow this action."""


# --- records ----------------------------------------------------------------------------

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


@dataclass(frozen=True)
class Condition:
    id: int
    campaign_id: int
    investigator_id: int
    label: str
    added_by: str
    added_at: str
    state_key: Optional[str] = None     # set by the bot (cocbot.pulp.states); None: a Keeper's condition
    bot_key: Optional[str] = None       # an insanity the bot set (cocbot.campaigns.sanity_day)

    def shown(self, lang: str) -> str:
        """The name the reader sees: a condition the bot set by its key, in the reader's language."""
        from cocbot.pulp.condition_text import condition_text
        return condition_text(self.state_key, self.bot_key, self.label, lang)


@dataclass(frozen=True)
class Event:
    id: int
    campaign_id: int
    investigator_id: Optional[int]
    actor_user_id: str
    kind: str
    field: Optional[str]
    old_value: Optional[str]
    new_value: Optional[str]
    reason: Optional[str]
    ref_id: Optional[int]
    reverts_event_id: Optional[int]
    reverted_by_event_id: Optional[int]
    created_at: str
    # for a pulp_* event, the detail_json of the pulp_events row it refers to (ref_id), else None
    pulp_detail: Optional[str] = None
    # for a private roll's record, the talent parts declared or applied on that roll (roll_talents)
    roll_detail: Optional[str] = None
    # a condition line's condition, when the bot set it: (state_key, bot_key), so it is named in the reader's language
    cond_keys: Optional[Tuple[Optional[str], Optional[str]]] = None
    mp_before: Optional[int] = None
    belief_source: Optional[int] = None

    @property
    def revertible(self) -> bool:
        conversion = self.kind == ek.BELIEF and self.belief_source is not None
        return ((conversion or self.kind in (ek.RESOURCE, ek.CONDITION_ADD, ek.CONDITION_REMOVE, ek.HP_HIT,
                                             RECOVERY_EVENT, SAN_OUTSIDE_DAY, ek.LUCK_POW_GAIN, ek.KEEPER_TALENT,
                                             ek.UNDERSTANDING_USED))
                and self.reverted_by_event_id is None and self.reverts_event_id is None)

    @property
    def quiet(self) -> bool:
        """A resource change made with `/keeper adjust quiet:` (marked by ref_id QUIET_REF; its revert posts nothing)."""
        return self.kind in (ek.RESOURCE, ek.HP_HIT) and self.ref_id == QUIET_REF


@dataclass(frozen=True)
class RosterEntry:
    participant: Participant
    investigator: Investigator          # the participating investigator
    conditions: Tuple[Condition, ...]


@dataclass(frozen=True)
class CampaignContext:
    """A request made in a campaign channel by a participating player."""
    campaign: Campaign
    investigator: Investigator          # the participating investigator
    participant: Participant
    rules: CampaignRules
    rules_version: int


@dataclass(frozen=True)
class ResourceChange:
    field: str
    old: Optional[int]
    new: int
    maximum: Optional[int]

    @property
    def consequential(self) -> bool:
        """Decreases and reaching 0 need confirmation."""
        return self.new == 0 or (self.old is not None and self.new < self.old)


# the investigator's column for each resource
COLUMNS = {"hp": "hp_current", "mp": "mp_current", "san": "san_current", "luck": "luck"}


def campaign_view(inv: Investigator, p: Participant) -> Investigator:
    """The investigator as seen inside a campaign: the same investigator (one set of values, migration 108)."""
    return inv


def resource_value(inv: Investigator, field: str) -> Optional[int]:
    return {"hp": inv.hp, "mp": inv.mp, "san": inv.san, "luck": inv.luck}[field]


def resource_max(inv: Investigator, field: str) -> Optional[int]:
    d = inv.derived()
    return {"hp": d.hp_max, "mp": d.mp_max, "san": d.san_max, "luck": LUCK_MAX}[field]


class CampaignService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)

    # --- lookups -----------------------------------------------------------------------
    def _campaign(self, campaign_id: int) -> Optional[Campaign]:
        r = self.conn.execute("SELECT campaign_id, name, status, created_by, created_at FROM campaigns "
                              "WHERE campaign_id=?", (int(campaign_id),)).fetchone()
        return Campaign(int(r[0]), r[1], r[2], r[3], r[4]) if r else None

    def _member(self, campaign_id: int, user_id: object) -> Optional[Member]:
        r = self.conn.execute(
            "SELECT campaign_id, user_id, role, status, invited_by, pending_investigator_id FROM campaign_members "
            "WHERE campaign_id=? AND user_id=?", (int(campaign_id), str(user_id))).fetchone()
        return Member(int(r[0]), r[1], r[2], r[3], r[4], r[5]) if r else None

    def role_of(self, campaign_id: int, user_id: object) -> Optional[str]:
        m = self._member(campaign_id, user_id)
        return m.role if m and m.status == "active" else None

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

    def _log(self, campaign_id: int, actor_id: object, kind: str, investigator_id: Optional[int] = None,
             field: Optional[str] = None, old: object = None, new: object = None, reason: Optional[str] = None,
             ref_id: Optional[int] = None, reverts: Optional[int] = None) -> int:
        st = self.conn.execute("SELECT name, status FROM campaigns WHERE campaign_id=?", (int(campaign_id),)).fetchone()
        if st is not None and st[1] != "active":    # nothing more is written to an ended campaign
            raise InvalidState(Msg("fx13k_ended", campaign=st[0]))
        cur = self.conn.execute(
            """
            INSERT INTO campaign_events (campaign_id, investigator_id, actor_user_id, kind, field, old_value,
                                         new_value, reason, ref_id, reverts_event_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (int(campaign_id), investigator_id, str(actor_id), kind, field,
             None if old is None else str(old), None if new is None else str(new), reason, ref_id, reverts),
        )
        return int(cur.lastrowid)

    def _set_value(self, campaign_id: int, investigator_id: int, field: str, value: Optional[int],
                   actor_id: object = None, *, source: Optional[int] = None) -> int:
        """Write one of the investigator's current values for a campaign writer, only while it is an active
        participant of an active campaign there; returns 1, else refuses (nothing written). No revision moves
        (docs/PULP.md). Every Sanity write here then reads Mythos Hardened's condition (the mark is
        set by actor_id; cocbot.campaigns.hardened.after_change)."""
        if field == "hp":
            raise ValueError("Use campaigns.hits for HP")
        n = self.conn.execute(
            f"UPDATE investigators SET {COLUMNS[field]}=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            f"WHERE investigator_id=? AND EXISTS (SELECT 1 FROM campaign_investigators ci JOIN campaigns c "
            f"ON c.campaign_id = ci.campaign_id WHERE ci.campaign_id=? AND ci.investigator_id=? "
            f"AND ci.status='active' AND c.status='active')",
            (value, int(investigator_id), int(campaign_id), int(investigator_id))).rowcount
        if n != 1:                                  # an archived campaign writes nothing
            raise InvalidState(Msg("not_in_campaign"))
        if field == "san":
            from cocbot.campaigns import hardened
            if actor_id is None:
                p = self._participant(campaign_id, investigator_id)
                actor_id = p.user_id if p is not None else None
            hardened.after_change(self, campaign_id, investigator_id, actor_id, source)
        return n

    def playing_elsewhere(self, investigator_id: int, campaign_id: int) -> Optional[Campaign]:
        """Another active campaign the investigator is an active participant of (one campaign at a time)."""
        r = self.conn.execute(
            "SELECT c.campaign_id FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
            "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' AND c.campaign_id<>? "
            "ORDER BY utc_epoch(ci.updated_at) DESC LIMIT 1", (int(investigator_id), int(campaign_id))).fetchone()
        return self._campaign(int(r[0])) if r else None

    def _one_campaign_gate(self, campaign_id: int, inv: Investigator, named: bool = True) -> None:
        other = self.playing_elsewhere(inv.id, campaign_id)
        if other is not None and not named:     # a Keeper approving is not told the other's name
            raise InvalidState(Msg("un_join_other_campaign_unnamed", name=inv.name))
        if other is not None:
            raise InvalidState(Msg("un_join_other_campaign", name=inv.name, campaign=other.name))

    @staticmethod
    def _clean_reason(reason: Optional[object]) -> Optional[str]:
        if reason is None:
            return None
        text = " ".join(str(reason).split())
        if len(text) > REASON_MAX_LEN:
            raise ValidationError(Msg("reason_too_long", max=REASON_MAX_LEN))
        return text or None

    def _tx(self):
        return _Transaction(self.conn)

    # --- campaigns ---------------------------------------------------------------------
    def create(self, actor_id: object, name: object, channel_id: Optional[object] = None,
               guild_id: Optional[object] = None) -> Campaign:
        clean = " ".join(str(name or "").split())
        if not clean or len(clean) > NAME_MAX_LEN:
            raise ValidationError(Msg("campaign_name_invalid", max=NAME_MAX_LEN))
        if channel_id is not None:
            self._check_channel_free(channel_id)
        # First rule profile: RAW under the default ruleset; Luck spending is a core rule in
        # Pulp (docs/PULP.md 2.1) and an optional one in 7e.
        ruleset = default_ruleset()
        first = dataclasses.replace(RAW_PROFILE, ruleset=ruleset, luck_spending=ruleset == PULP)
        with self._tx():
            cur = self.conn.execute("INSERT INTO campaigns (name, created_by) VALUES (?, ?)", (clean, str(actor_id)))
            cid = int(cur.lastrowid)
            self.conn.execute("INSERT INTO campaign_members (campaign_id, user_id, role, status) "
                              "VALUES (?, ?, 'keeper', 'active')", (cid, str(actor_id)))
            self.conn.execute("INSERT INTO campaign_rules (campaign_id, version, rules_json, created_by) "
                              "VALUES (?, 1, ?, ?)", (cid, first.to_json(), str(actor_id)))
            self._log(cid, actor_id, ek.CREATED, new=clean)
            self._log(cid, actor_id, ek.GAME_DAY, new=1)     # starting the campaign begins day 1 (sanity_day)
            if channel_id is not None:
                self._link(cid, actor_id, channel_id, guild_id)
        return self._campaign(cid)  # type: ignore[return-value]

    def get(self, actor_id: object, campaign_id: int) -> Tuple[Campaign, Member]:
        """Campaign + the actor's membership (any active role); an ended campaign too (a read)."""
        return self._require(campaign_id, actor_id, (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER), read=True)

    def list_for(self, actor_id: object, roles: Sequence[str] = (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER)
                 ) -> List[Tuple[Campaign, str]]:
        marks = ",".join("?" for _ in roles)
        rows = self.conn.execute(
            f"SELECT c.campaign_id, m.role FROM campaigns c JOIN campaign_members m ON m.campaign_id=c.campaign_id "
            f"WHERE m.user_id=? AND m.status='active' AND c.status='active' AND m.role IN ({marks}) "
            f"ORDER BY lower(c.name)", (str(actor_id), *roles)).fetchall()
        return [(self._campaign(int(r[0])), r[1]) for r in rows]  # type: ignore[misc]

    def campaign_for_channel(self, channel_id: Optional[object]) -> Optional[Campaign]:
        if channel_id is None:
            return None
        r = self.conn.execute("SELECT c.campaign_id FROM campaign_channels ch JOIN campaigns c "
                              "ON c.campaign_id=ch.campaign_id WHERE ch.channel_id=? AND c.status='active'",
                              (str(channel_id),)).fetchone()
        return self._campaign(int(r[0])) if r else None

    def channels(self, actor_id: object, campaign_id: int) -> List[str]:
        self.get(actor_id, campaign_id)
        return [r[0] for r in self.conn.execute(
            "SELECT channel_id FROM campaign_channels WHERE campaign_id=? ORDER BY utc_epoch(added_at) NULLS LAST", (int(campaign_id),))]

    def _check_channel_free(self, channel_id: object, campaign_id: Optional[int] = None) -> None:
        # a link an ended campaign still holds (none since the end unlinks them) does not hold the
        # channel; _link drops it
        r = self.conn.execute("SELECT ch.campaign_id FROM campaign_channels ch JOIN campaigns c "
                              "ON c.campaign_id = ch.campaign_id WHERE ch.channel_id=? AND c.status='active'",
                              (str(channel_id),)).fetchone()
        if r and int(r[0]) != campaign_id:
            raise InvalidState(Msg("channel_taken"))

    def _link(self, campaign_id: int, actor_id: object, channel_id: object, guild_id: Optional[object]) -> None:
        self.conn.execute("DELETE FROM campaign_channels WHERE channel_id=? AND campaign_id IN (SELECT campaign_id "
                          "FROM campaigns WHERE status<>'active')", (str(channel_id),))
        self.conn.execute("INSERT INTO campaign_channels (channel_id, campaign_id, guild_id, added_by) "
                          "VALUES (?, ?, ?, ?)", (str(channel_id), int(campaign_id),
                                                   None if guild_id is None else str(guild_id), str(actor_id)))
        self._log(campaign_id, actor_id, ek.CHANNEL_LINK, new=str(channel_id))

    def link_channel(self, actor_id: object, campaign_id: int, channel_id: object,
                     guild_id: Optional[object] = None) -> None:
        self._require(campaign_id, actor_id, (ROLE_KEEPER,))
        self._check_channel_free(channel_id, int(campaign_id))
        if str(channel_id) in self.channels(actor_id, campaign_id):
            return
        with self._tx():
            self._link(campaign_id, actor_id, channel_id, guild_id)

    def unlink_channel(self, actor_id: object, campaign_id: int, channel_id: object) -> None:
        self._require(campaign_id, actor_id, (ROLE_KEEPER,))
        with self._tx():
            n = self.conn.execute("DELETE FROM campaign_channels WHERE channel_id=? AND campaign_id=?",
                                  (str(channel_id), int(campaign_id))).rowcount
            if not n:
                raise NotFound(Msg("channel_not_linked"))
            self._log(campaign_id, actor_id, ek.CHANNEL_UNLINK, old=str(channel_id))

    # --- membership ----------------------------------------------------------------------
    def _set_member(self, campaign_id: int, user_id: object, role: str, status: str,
                    invited_by: Optional[object] = None, pending: Optional[int] = None) -> None:
        self.conn.execute(
            """
            INSERT INTO campaign_members (campaign_id, user_id, role, status, invited_by, pending_investigator_id)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(campaign_id, user_id) DO UPDATE SET role=excluded.role, status=excluded.status,
              invited_by=COALESCE(excluded.invited_by, campaign_members.invited_by),
              pending_investigator_id=excluded.pending_investigator_id,
              updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
            """,
            (int(campaign_id), str(user_id), role, status, None if invited_by is None else str(invited_by), pending),
        )

    def membership_revision(self, campaign_id, user_id, *, request=False):
        """An older snapshot without a revision is valid only for the first request or membership."""
        if request:
            where, args = "actor_user_id=? AND kind=?", (str(user_id), ek.REQUEST)
        else:
            where, args = "new_value=? AND kind IN (?,?)", (str(user_id), ek.JOIN, ek.ASSISTANT_ADD)
        rows = self.conn.execute(f"SELECT event_id FROM campaign_events WHERE campaign_id=? AND {where} "
                                 "ORDER BY event_id DESC LIMIT 2", (campaign_id, *args)).fetchall()
        return rows[0][0] if len(rows) == 2 else None

    def invite(self, actor_id: object, campaign_id: int, user_id: object) -> str:
        """Invite a player, or approve them if they already asked to join. Returns the new status."""
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        if str(user_id) == str(actor_id):
            raise InvalidState(Msg("cannot_invite_self"))
        m = self._member(campaign_id, user_id)
        if m and m.status == "active":
            raise InvalidState(Msg("already_member"))
        if m and m.status == "requested":
            return self.approve(actor_id, campaign_id, user_id)
        with self._tx():
            self._set_member(campaign_id, user_id, ROLE_PLAYER, "invited", invited_by=actor_id)
            self._log(campaign_id, actor_id, ek.INVITE, new=str(user_id))
        return "invited"

    def join(self, actor_id: object, campaign_id: int, investigator_id: int, expect_rev: Optional[int] = None) -> str:
        """A player joins with one of their own investigators.

        Invited players become active immediately; anyone else creates a
        request that a Keeper must approve. Returns 'active' or 'requested'. Starting to play changes what the
        investigator's sheet editor offers, so its revision moves then (docs/PULP.md "Out-of-date
        screens"); ``expect_rev`` is compared first.
        """
        self.investigators.check_current(actor_id, investigator_id, expect_rev)
        camp = self._campaign(campaign_id)
        if camp is None or camp.status != "active":
            raise NotFound(Msg("campaign_not_found"))
        inv = self.investigators.get(actor_id, investigator_id, include_archived=False)   # ownership
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("join_needs_ready"))
        m = self._member(campaign_id, actor_id)
        if m and m.status == "active" and m.role in KEEPER_ROLES:
            raise InvalidState(Msg("keepers_do_not_join"))
        current = self._active_participant_of_user(campaign_id, actor_id)
        if current is not None:
            raise InvalidState(Msg("already_participating"))
        self._one_campaign_gate(campaign_id, inv)
        self._ruleset_gate(campaign_id, inv)
        self._package_gate(campaign_id, inv)
        if m and m.status in ("invited", "active"):
            with self._tx():
                touch(self.conn, inv.id, expect_rev)
                self._set_member(campaign_id, actor_id, ROLE_PLAYER, "active")
                self._activate(campaign_id, actor_id, inv, actor_id)
            return "active"
        with self._tx():
            self._set_member(campaign_id, actor_id, ROLE_PLAYER, "requested", pending=inv.id)
            self._log(campaign_id, actor_id, ek.REQUEST, investigator_id=inv.id)
        return "requested"

    def _activate(self, campaign_id: int, user_id: object, inv: Investigator, actor_id: object) -> None:
        """Create or reactivate the participation (the values stay the investigator's own: nothing is copied)."""
        p = self._participant(campaign_id, inv.id)
        if p is None:
            self.conn.execute(
                "INSERT INTO campaign_investigators (campaign_id, investigator_id, user_id) VALUES (?, ?, ?)",
                (int(campaign_id), inv.id, str(user_id)))
        else:
            self.conn.execute("UPDATE campaign_investigators SET status='active', "
                              "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                              "WHERE campaign_id=? AND investigator_id=?", (int(campaign_id), inv.id))
        # skills over the campaign's cap on starting skills, kept with the join in the campaign history
        # (a direct join by an invited player tells the Keeper nothing else); its English text, like a reason
        # composed to fit the reason's length: as many names as fit, then how many more (over_cap_list)
        over = self._cap_over(campaign_id, inv)
        reason = None
        if over is not None:
            from cocbot.occupations.rules import fit_over_cap_list
            cap, entries = over
            reason = fit_over_cap_list(lambda skills: str(Msg("ha_join_over_cap_history", name=inv.name, cap=cap,
                                                              skills=skills)), entries, REASON_MAX_LEN)
        join_event = self._log(campaign_id, actor_id, ek.JOIN, investigator_id=inv.id, new=str(user_id), reason=reason)
        if inv.san is not None and int(inv.san) <= 0 and join_event is not None:
            # a hero joining at Sanity 0 is permanently insane (Keeper Rulebook p. 156): the condition the
            # bot sets at 0, once (its event's ref_id: the join)
            from cocbot.campaigns import sanity_day
            sanity_day._set(self, actor_id, campaign_id, inv.id, sanity_day.PERMANENT,
                            render("s2_cond_permanent", "en"), int(join_event), True)
        # a returning hero's hit points may have changed while away (healed in another campaign or on the
        # personal sheet): the states the campaign held already follow them. Judged before the carried
        # marks arrive, so a mark that travelled arrives as it was and is never reconciled away
        from cocbot.pulp.states import reconcile
        self.last_states = reconcile(self, campaign_id, inv.id, inv.hp, actor_id)
        # the marks the investigator carries from an earlier campaign, set through this campaign's own
        # writers (cocbot.campaigns.carried); what the join note names is what the campaign then holds
        from cocbot.campaigns import carried
        self.last_arrival = carried.arrive(self, campaign_id, inv.id, actor_id, join_event)
        from cocbot.campaigns import hardened      # Cthulhu Mythos already above Sanity at the join
        self.last_join_hardened = inv.id if hardened.check(self, campaign_id, inv.id, actor_id) else None

    def pending(self, actor_id: object, campaign_id: int) -> List[Tuple[Member, Optional[Investigator]]]:
        self._require(campaign_id, actor_id, KEEPER_ROLES, read=True)
        rows = self.conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND status='requested' "
                                 "ORDER BY utc_epoch(updated_at) NULLS LAST", (int(campaign_id),)).fetchall()
        out = []
        for (uid,) in rows:
            m = self._member(campaign_id, uid)
            inv = repo.get(self.conn, m.pending_investigator_id) if m and m.pending_investigator_id else None
            out.append((m, inv))
        return out

    def approve(self, actor_id: object, campaign_id: int, user_id: object, expect_rev: Optional[int] = None) -> str:
        """A Keeper accepts a request to join: the investigator starts playing, and its revision moves (join)."""
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        m = self._member(campaign_id, user_id)
        if m is None or m.status != "requested":
            raise NotFound(Msg("no_request"))
        inv = repo.get(self.conn, m.pending_investigator_id) if m.pending_investigator_id else None
        if inv is not None:
            check_current(self.conn, inv.id, expect_rev)
        if inv is None or inv.owner_user_id != str(user_id) or inv.is_archived or inv.status != STATUS_READY:
            raise InvalidState(Msg("request_investigator_unavailable"))
        if self._active_participant_of_user(campaign_id, user_id) is not None:
            raise InvalidState(Msg("already_participating"))
        self._one_campaign_gate(campaign_id, inv, named=False)
        self._ruleset_gate(campaign_id, inv)    # the campaign's ruleset may have changed since the request
        self._package_gate(campaign_id, inv)    # and its rule on experience packages
        with self._tx():
            touch(self.conn, inv.id, expect_rev)
            self._set_member(campaign_id, user_id, ROLE_PLAYER, "active", invited_by=actor_id)
            self._activate(campaign_id, user_id, inv, actor_id)
        return "active"

    def _ruleset_gate(self, campaign_id: int, inv: Investigator) -> None:
        """A participant plays the campaign's ruleset unless the campaign allows others (rule
        ``allow_other_ruleset``). Checked by every path that activates a participant (join, approve)."""
        _, rules = self._rules(campaign_id)
        if inv.ruleset != rules.ruleset and not rules.allow_other_ruleset:
            raise InvalidState(Msg("join_ruleset_mismatch", name=inv.name, hero=inv.ruleset, campaign=rules.ruleset))

    def _package_gate(self, campaign_id: int, inv: Investigator) -> None:
        """A hero with an experience package joins only a campaign that allows them (rule
        experience_packages). Checked by join and approve, like the ruleset."""
        if not inv.experience_package:
            return
        _, rules = self._rules(campaign_id)
        if not rules.experience_packages:
            from cocbot.characters.experience import package_label
            raise InvalidState(Msg("xp_join_refused", name=inv.name, package=package_label(self.conn, inv)))

    def join_warnings(self, campaign_id: int, inv: Investigator) -> Tuple[Msg, ...]:
        """Notes to show when ``inv`` joins (or a Keeper approves it); they never block. Internal read:
        the caller already holds the investigator through an authorized path (its owner, or
        ``pending`` for a Keeper). A hero of another ruleset where the campaign allows it, and a Pulp
        hero whose creation talents differ from the ``pulp_talents`` of a Pulp campaign (docs/PULP.md 1.20)."""
        _, rules = self._rules(campaign_id)
        out: List[Msg] = []
        if inv.ruleset != rules.ruleset and rules.allow_other_ruleset:
            out.append(Msg("join_ruleset_mixed", name=inv.name, hero=inv.ruleset, campaign=rules.ruleset))
        if inv.is_pulp and rules.ruleset == PULP:      # the talents number is a Pulp campaign's setting
            have = sum(1 for _, kind, source, _ in repo.load_talents(self.conn, inv.id)
                       if kind == "pulp" and source == "creation")
            if have != rules.pulp_talents:
                out.append(Msg("join_talents_differ", name=inv.name, have=have, n=rules.pulp_talents))
        note = self._cap_note(campaign_id, inv)
        if note is not None:
            out.append(note)
        if inv.san is not None and int(inv.san) <= 0:  # joins permanently insane (_activate sets it)
            out.append(Msg("sw_p_join_san_zero", name=inv.name, label=render("s2_cond_permanent", "en")))
            if rules.ruleset == PULP:
                out.append(Msg("fx18z_blaze"))
        if rules.ruleset == PULP and rules.pulp_low_hp and inv.is_pulp and not inv.low_pulp_hp:
            # a finished hero keeps its own hit points until the Keeper applies the rule
            # (/keeper low_hp); nothing is changed here
            camp = self._campaign(campaign_id)
            out.append(Msg("cs_k_join_low_hp", name=inv.name, hp=inv.derived().hp_max,
                           campaign=camp.name if camp else "—"))
        if inv.experience_package:                    # the Keeper hears which package the hero has
            from cocbot.characters.experience import package_label
            out.append(Msg("xp_join_note", name=inv.name, package=package_label(self.conn, inv)))
        # the marks carried from an earlier campaign: what the join set, else (a request not yet
        # approved) what it will set
        from cocbot.campaigns import carried
        last = self.last_arrival
        done = last is not None and last.investigator_id == inv.id
        marks = carried.note(last if done else carried.preview(self, campaign_id, inv.id), done)
        if marks is not None:
            out.append(marks)
        if done and self.last_join_hardened == inv.id:      # marked as it joined
            out.append(Msg("b16n_hardened_set", name=inv.name))
        if inv.imported_sheet:                        # made from an imported sheet, and its warnings
            from cocbot.export.sheet_import import join_note
            note = join_note(inv)
            if note is not None:
                out.append(note)
        return tuple(out)

    def _cap_note(self, campaign_id: int, inv: Investigator) -> Optional[Msg]:
        """The joining hero's skills over the campaign's cap on starting skills (_cap_over), as a note; None
        when there are none or the campaign has no cap. A note, never a block (docs/PULP.md "Making a character for
        a campaign"). Its list is bounded (cocbot.occupations.rules.over_cap_list)."""
        over = self._cap_over(campaign_id, inv)
        if over is None:
            return None
        from cocbot.occupations.rules import over_cap_list
        cap, entries = over
        return Msg("ha_join_over_cap", name=inv.name, cap=cap, skills=over_cap_list(entries))

    def _cap_over(self, campaign_id: int, inv: Investigator) -> Optional[Tuple[int, List[Tuple[Dict[str, str], int]]]]:
        """The campaign's cap and the hero's skills whose value is over it and above the skill's base, each as (its
        name per language, value); Credit Rating (it follows its occupation's range) and Cthulhu Mythos (not raised
        at creation) excepted. None when there are none or the campaign has no cap."""
        _, rules = self._rules(campaign_id)
        if not rules.skill_cap:
            return None
        from cocbot.occupations.rules import CREDIT_RATING, CTHULHU_MYTHOS
        bases = skill_bases(self.conn, inv)
        over = [(k, int(v)) for k, v in sorted(inv.skills.items())
                if k not in (CREDIT_RATING, CTHULHU_MYTHOS) and int(v) > rules.skill_cap
                and int(v) > int(bases.get(k) or 0)]
        if not over:
            return None
        names = {}
        for lang in ("en", "zh"):
            names[lang] = skill_names(self.conn, lang)
            names[lang].update(names_for(self.conn, [k for k, _ in over], lang, investigator=inv))
        return rules.skill_cap, [({lang: names[lang].get(k, k) for lang in ("en", "zh")}, v) for k, v in over]

    def deny(self, actor_id: object, campaign_id: int, user_id: object) -> None:
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        m = self._member(campaign_id, user_id)
        if m is None or m.status != "requested":
            raise NotFound(Msg("no_request"))
        with self._tx():
            self._set_member(campaign_id, user_id, ROLE_PLAYER, "removed")
            self._log(campaign_id, actor_id, ek.DENY, new=str(user_id))

    def remove_player(self, actor_id: object, campaign_id: int, user_id: object,
                      reason: Optional[str] = None, expect_rev: Optional[int] = None) -> None:
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        m = self._member(campaign_id, user_id)
        if m is None or m.status == "removed":
            raise NotFound(Msg("not_a_member"))
        if m.role in KEEPER_ROLES:
            raise InvalidState(Msg("remove_keeper_via_assistant"))
        with self._tx():
            self._leave(campaign_id, user_id, actor_id, ek.REMOVE, self._clean_reason(reason), expect_rev)

    def leave(self, actor_id: object, campaign_id: int, expect_rev: Optional[int] = None) -> None:
        camp, m = self._require(campaign_id, actor_id, (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER))
        if m.role == ROLE_KEEPER:
            raise InvalidState(Msg("primary_cannot_leave"))
        with self._tx():
            self._leave(campaign_id, actor_id, actor_id, ek.LEAVE, None, expect_rev)

    def _leave(self, campaign_id: int, user_id: object, actor_id: object, kind: str, reason: Optional[str],
               expect_rev: Optional[int] = None) -> None:
        """The participation ends; the investigator who stops playing changes (what its sheet editor offers), so
        its revision moves first (join). Its values are its own and stay as they are."""
        p = self._active_participant_of_user(campaign_id, user_id)
        if p is not None:
            from cocbot.campaigns import carried       # the marks go with the investigator
            carried.take(self, campaign_id, p.investigator_id, actor_id)
            touch(self.conn, p.investigator_id, expect_rev)
            self.conn.execute("UPDATE campaign_investigators SET status='left', "
                              "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                              "WHERE campaign_id=? AND investigator_id=?", (int(campaign_id), p.investigator_id))
        m = self._member(campaign_id, user_id)
        self._set_member(campaign_id, user_id, m.role if m else ROLE_PLAYER, "removed")
        self._log(campaign_id, actor_id, kind, investigator_id=p.investigator_id if p else None,
                  old=str(user_id), reason=reason)

    def set_assistant(self, actor_id: object, campaign_id: int, user_id: object, enabled: bool) -> None:
        self._require(campaign_id, actor_id, (ROLE_KEEPER,))
        if str(user_id) == str(actor_id):
            raise InvalidState(Msg("cannot_change_own_role"))
        m = self._member(campaign_id, user_id)
        with self._tx():
            if enabled:
                if self._active_participant_of_user(campaign_id, user_id) is not None:
                    raise InvalidState(Msg("assistant_is_player"))
                self._set_member(campaign_id, user_id, ROLE_ASSISTANT, "active", invited_by=actor_id)
                self._log(campaign_id, actor_id, ek.ASSISTANT_ADD, new=str(user_id))
            else:
                if m is None or m.role != ROLE_ASSISTANT or m.status != "active":
                    raise NotFound(Msg("not_an_assistant"))
                self._set_member(campaign_id, user_id, ROLE_ASSISTANT, "removed")
                self._log(campaign_id, actor_id, ek.ASSISTANT_REMOVE, old=str(user_id))

    def members(self, actor_id: object, campaign_id: int) -> List[Member]:
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        rows = self.conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND status='active' "
                                 "ORDER BY role, utc_epoch(updated_at) NULLS LAST", (int(campaign_id),)).fetchall()
        return [self._member(campaign_id, r[0]) for r in rows]  # type: ignore[misc]

    # --- roster and campaign state -------------------------------------------------------
    def _view(self, p: Participant) -> Investigator:
        inv = repo.get(self.conn, p.investigator_id)
        if inv is None:   # pragma: no cover - FK cascade removes participants of deleted investigators
            raise NotFound(Msg("campaign_not_found"))
        return campaign_view(inv, p)

    def conditions(self, campaign_id: int, investigator_id: int) -> Tuple[Condition, ...]:
        """Internal read: callers have already authorized (Keeper ``entry`` or the owner's own ``context``)."""
        rows = self.conn.execute(
            "SELECT condition_id, campaign_id, investigator_id, label, added_by, added_at, state_key, bot_key "
            "FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND removed_at IS NULL "
            "ORDER BY condition_id", (int(campaign_id), int(investigator_id))).fetchall()
        return tuple(Condition(int(r[0]), int(r[1]), int(r[2]), r[3], r[4], r[5], r[6], r[7]) for r in rows)

    def roster(self, actor_id: object, campaign_id: int) -> List[RosterEntry]:
        self._require(campaign_id, actor_id, KEEPER_ROLES, read=True)
        rows = self.conn.execute(
            "SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active' "
            "ORDER BY utc_epoch(joined_at) NULLS LAST", (int(campaign_id),)).fetchall()
        out = []
        for (iid,) in rows:
            p = self._participant(campaign_id, iid)
            out.append(RosterEntry(p, self._view(p), self.conditions(campaign_id, iid)))  # type: ignore[arg-type]
        return out

    def entry(self, actor_id: object, campaign_id: int, investigator_id: int) -> RosterEntry:
        """One participating investigator (Keepers only, active participants only)."""
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        p = self._participant(campaign_id, investigator_id)
        if p is None or p.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        return RosterEntry(p, self._view(p), self.conditions(campaign_id, investigator_id))

    def preview_adjust(self, actor_id: object, campaign_id: int, investigator_id: int,
                       values: Dict[str, int]) -> List[ResourceChange]:
        """Validate new absolute values; nothing is saved."""
        entry = self.entry(actor_id, campaign_id, investigator_id)
        inv = entry.investigator
        changes = []
        for field, new in values.items():
            if field not in RESOURCES:
                raise ValidationError(Msg("unknown_resource", field=field))
            maximum = resource_max(inv, field)
            if maximum is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            top = MP_CEILING if field == "mp" else maximum      # a Keeper's change, above the maximum
            if not isinstance(new, int) or not 0 <= new <= top:
                raise ValidationError(Msg("resource_out_of_range", field=field.upper(), max=top,
                                          value=new))
            old = resource_value(inv, field)
            if old != new:
                changes.append(ResourceChange(field, old, new, maximum))
        return changes

    def adjust(self, actor_id: object, campaign_id: int, investigator_id: int, values: Dict[str, int],
               reason: Optional[str] = None, confirmed: bool = False,
               expected: Optional[Dict[str, Optional[int]]] = None,
               losses: Optional[Dict[str, int]] = None) -> List[ResourceChange]:
        """Set the investigator's values from the campaign (absolute). Decreases and reaching 0 require ``confirmed``.

        ``expected`` holds the values the Keeper saw when previewing; if any has
        changed since (another Keeper, a revert), nothing is saved. ``losses`` (the Console's relative input): the
        drop typed for a field, which is the hit for HP (all of it, where it stopped at 0); a hit on a Pulp hero
        already at 0 is judged by campaigns.hits in either ruleset.
        """
        reason = self._clean_reason(reason)
        from cocbot.campaigns.quick_adjust import keeper_adjust
        with one_tx(self.conn) as tx:
            if expected:
                from cocbot.campaigns.quick_adjust import refuse_if_changed
                refuse_if_changed(self, actor_id, campaign_id, investigator_id, expected)
            changes = self.preview_adjust(actor_id, campaign_id, investigator_id, values)
            zero = self.zero_hit(actor_id, campaign_id, investigator_id, values, losses)
            if (any(c.consequential for c in changes) or zero) and not confirmed:
                raise InvalidState(Msg("confirm_needed"))
            raw = {k: str(v) for k, v in values.items()}
            if (losses or {}).get("hp") and "hp" in raw:
                raw["hp"] = f"-{losses['hp']}"
            result = keeper_adjust(tx, actor_id, campaign_id, investigator_id,
                                   raw, reason, expected=expected)
            self.last_states, self.last_zero_hit = result.states, result.zero_hit
            self.last_adjust_hardened = result.hardened_set
        return changes

    def zero_hit(self, actor_id: object, campaign_id: int, investigator_id: int, values: Dict[str, int],
                 losses: Optional[Dict[str, int]]) -> Optional[int]:
        """The size of a hit typed for an investigator already at 0 hit points (nothing to write; it is judged in
        either ruleset), else None."""
        loss = (losses or {}).get("hp")
        if not loss or values.get("hp") != 0:
            return None
        inv = self.entry(actor_id, campaign_id, investigator_id).investigator
        return int(loss) if resource_value(inv, "hp") == 0 else None

    last_zero_hit: Optional[int] = None
    last_adjust_hardened: bool = False          # the Console's change set Mythos Hardened

    def add_condition(self, actor_id: object, campaign_id: int, investigator_id: int, label: object,
                      reason: Optional[str] = None) -> Condition:
        self.entry(actor_id, campaign_id, investigator_id)
        text = " ".join(str(label or "").split())
        if not text or len(text) > CONDITION_MAX_LEN:
            raise ValidationError(Msg("condition_invalid", max=CONDITION_MAX_LEN))
        active = self.conditions(campaign_id, investigator_id)
        if any(c.label.lower() == text.lower() for c in active):
            raise InvalidState(Msg("condition_duplicate"))
        if len(active) >= MAX_CONDITIONS:
            raise InvalidState(Msg("condition_limit", max=MAX_CONDITIONS))
        with self._tx():
            cond_id = self._insert_condition(campaign_id, investigator_id, text, actor_id, self._clean_reason(reason))
        return next(c for c in self.conditions(campaign_id, investigator_id) if c.id == cond_id)

    def _insert_condition(self, campaign_id: int, investigator_id: int, text: str, actor_id: object,
                          reason: Optional[str], once: bool = False) -> Optional[int]:
        """A Keeper's condition written with its history line (inside the caller's transaction); add_condition's writer,
        also used for a condition that arrives with a joining investigator (carried). once: not when
        one with the same label (letter case aside) is held already (None then)."""
        if once and any(c.label.lower() == text.lower() for c in self.conditions(campaign_id, investigator_id)):
            return None
        cur = self.conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by) "
                                "VALUES (?, ?, ?, ?)", (int(campaign_id), int(investigator_id), text, str(actor_id)))
        cond_id = int(cur.lastrowid)
        self._log(campaign_id, actor_id, ek.CONDITION_ADD, investigator_id, "condition", None, text, reason,
                  ref_id=cond_id)
        return cond_id

    def remove_condition(self, actor_id: object, campaign_id: int, condition_id: int,
                         reason: Optional[str] = None) -> None:
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        r = self.conn.execute("SELECT investigator_id, label FROM campaign_conditions WHERE condition_id=? "
                              "AND campaign_id=? AND removed_at IS NULL", (int(condition_id), int(campaign_id))
                              ).fetchone()
        if r is None:
            raise NotFound(Msg("condition_not_found"))
        self.entry(actor_id, campaign_id, int(r[0]))
        k = self.conn.execute("SELECT state_key FROM campaign_conditions WHERE condition_id=?",
                              (int(condition_id),)).fetchone()
        if k is not None and k[0] == "dead":
            from cocbot.pulp.states import con_zero_refusal     # not while CON is 0
            why = con_zero_refusal(self, campaign_id, int(r[0]))
            if why is not None:
                raise InvalidState(why)
        with self._tx():
            self.conn.execute("UPDATE campaign_conditions SET removed_by=?, "
                              "removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE condition_id=?",
                              (str(actor_id), int(condition_id)))
            self._log(campaign_id, actor_id, ek.CONDITION_REMOVE, int(r[0]), "condition", r[1], None,
                      self._clean_reason(reason), ref_id=int(condition_id))

    # --- history and reverts -----------------------------------------------------------------
    def _event(self, campaign_id: int, event_id: int) -> Optional[Event]:
        r = self.conn.execute(
            "SELECT ce.event_id, ce.campaign_id, ce.investigator_id, ce.actor_user_id, ce.kind, ce.field, ce.old_value, "
            "ce.new_value, ce.reason, ce.ref_id, ce.reverts_event_id, ce.reverted_by_event_id, ce.created_at, "
            "pe.detail_json, ce.mp_before, ce.belief_source FROM campaign_events ce "
            # a Pulp event's line shows its outcome, read from the pulp_events row it refers to
            f"LEFT JOIN pulp_events pe ON pe.event_id = ce.ref_id AND substr(ce.kind, 1, {len(ek.PULP_PREFIX)}) = '{ek.PULP_PREFIX}' "
            "WHERE ce.campaign_id=? AND ce.event_id=?", (int(campaign_id), int(event_id))).fetchone()
        if not r:
            return None
        ev = Event(*r[:-2], mp_before=r[-2], belief_source=r[-1])
        if ev.ref_id is not None and (ev.kind in (ek.CONDITION_ADD, ek.CONDITION_REMOVE)
                                      or (ev.kind == ek.REVERT and ev.field == "condition")):
            k = self.conn.execute("SELECT state_key, bot_key FROM campaign_conditions WHERE condition_id=?",
                                  (int(ev.ref_id),)).fetchone()
            if k is not None and (k[0] or k[1]):
                ev = dataclasses.replace(ev, cond_keys=(k[0], k[1]))
        if ev.kind == ek.ROLL and ev.ref_id is not None:     # what talents did to the roll
            from cocbot.pulp.roll_talents import keeper_record
            ev = dataclasses.replace(ev, roll_detail=keeper_record(self.conn, ev.ref_id))
        return ev

    def history(self, actor_id: object, campaign_id: int, investigator_id: Optional[int] = None,
                limit: int = 15, offset: int = 0, *, recent=False) -> List[Event]:
        """Newest first; ``offset``: how many newer lines to skip (the History screen's pages)."""
        self._require(campaign_id, actor_id, KEEPER_ROLES, read=True)
        return self._history(campaign_id, investigator_id, limit, offset, recent=recent)

    def _history(self, campaign_id, investigator_id=None, limit=15, offset=0, *, recent=False):
        """Internal data for Keeper History and the operator's local bug reports only."""
        sql = ("SELECT event_id FROM campaign_events e WHERE campaign_id=?"
               + (" AND investigator_id=?" if investigator_id is not None else "")
               + (f" AND NOT ({RECEIPT_ONLY})" if recent else "")
               + " ORDER BY event_id DESC LIMIT ? OFFSET ?")
        args = (int(campaign_id),) + ((int(investigator_id),) if investigator_id is not None else ()) + (
            int(limit), max(0, int(offset)))
        return [self._event(campaign_id, r[0]) for r in self.conn.execute(sql, args)]  # type: ignore[misc]

    last_states: tuple = ()     # the states the last adjust, revert or Pulp HP change set or removed
    last_join_hardened: Optional[int] = None    # the investigator the last join marked Mythos Hardened
    last_arrival = None         # what the last join set from the marks carried (carried.Arrival)
    last_withdrawn = None       # what the last revert of a SAN change did to the insanities (sanity_day.Settled)
    last_hardened_withdrawn = False
    last_belief_restored = False
    last_linked_belief = None
    last_permanent_set = False  # the last revert set Permanently insane (Sanity 0)
    last_arrived_kept: tuple = ()   # a revert of a line from before the hero's last join: the marks that
                                    # arrived with that join, which it leaves (carried.Mark)

    def later_belief(self, investigator_id: int, event_id: int) -> bool:
        """A conversion or Keeper correction that still stands on this sheet."""
        return self.conn.execute("SELECT 1 FROM campaign_events WHERE investigator_id=? AND event_id>? "
                                 f"AND reverted_by_event_id IS NULL AND (kind='{ek.BELIEF}' OR belief_source IS NOT NULL)",
                                 (investigator_id, event_id)).fetchone() is not None

    last_fatal_roll: Optional[int] = None

    def _undo_fatal(self, actor, cid, entry, group, reason):
        from cocbot.pulp.states import after_revert, later_lines, held, DEAD, STABILISED, DYING
        ruling, death, removal, hp = group
        iid = entry.investigator.id
        with one_tx(self.conn) as tx:
            svc = CampaignService(tx)
            svc.require_keeper(actor, cid)
            receipt = svc._event(cid, ruling)
            if receipt.reverted_by_event_id is not None:
                raise InvalidState(Msg("already_reverted"))
            later = [e for e in later_lines(tx, cid, iid, ruling) if e not in group]
            if later:
                raise InvalidState(self._newest_first(cid, entry.investigator.name, later))
            current = held(tx, cid, iid).get(DEAD)
            if (not current or current.source != (hp or ruling) or svc._participant(cid, iid).hp != 0
                    or current.condition_id != svc._event(cid, death).ref_id):
                raise InvalidState(Msg("fx17c2_patient_changed"))
            # Undo Dead explicitly. A fresh condition_remove would block a later undo of the original hit.
            tx.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                       "WHERE condition_id=?", (str(actor), current.condition_id))
            back = svc._log(cid, actor, ek.REVERT, iid, "condition", svc._event(cid, death).new_value, None,
                            reason, ref_id=current.condition_id, reverts=death)
            tx.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id IN (?,?)",
                       (back, ruling, death))
            if hp:
                from cocbot.campaigns.hits import change
                back = change(svc, cid, iid, actor, "revert", 0, 1, reason=reason, reverts=hp).event
                tx.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, hp))
            self.last_states = after_revert(svc, cid, iid, hp or ruling, 0, int(bool(hp)), actor)
            if (STABILISED if hp else DYING) not in held(tx, cid, iid):
                raise InvalidState(Msg("fx17c2_patient_changed"))
            self.last_fatal_roll = receipt.ref_id
            return svc._event(cid, back)

    def revert(self, actor_id: object, campaign_id: int, event_id: int, reason: Optional[str] = None) -> Event:
        """Undo a resource change, condition change or conversion by recording a new, opposite event.

        Refused if the value changed again since (so a later change is never
        silently overwritten), if the event was already reverted, or if it is
        itself a revert. A change to hit points is reverted newest first (refused while a later line
        changing that investigator's hit points or wound marks stands: states.later_lines); a wound mark's removal is
        not reverted when the mark would not fit (states.mark_back_refusal).
        """
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        reason = self._clean_reason(reason)
        self.last_states, self.last_withdrawn = (), None
        self.last_fatal_roll = None
        self.last_hardened_withdrawn = False
        self.last_belief_restored = False
        self.last_linked_belief = None
        self.last_arrived_kept = ()
        self.last_permanent_set = False     # this revert set Permanently insane (Sanity 0)
        ev = self._event(campaign_id, event_id)
        if ev is None:
            raise NotFound(Msg("event_not_found"))
        if ev.reverted_by_event_id is not None:
            raise InvalidState(Msg("already_reverted"))
        if not ev.revertible:
            raise InvalidState(self._mythos_way(Msg("not_revertible"), ev))
        entry = self.entry(actor_id, campaign_id, ev.investigator_id)  # participant must still be active
        group = self.conn.execute("SELECT ruling, death, removal, temporary_hp FROM fatal_rulings "
                                  "WHERE death=? OR removal=? OR temporary_hp=?", (ev.id, ev.id, ev.id)).fetchone()
        if group:
            return self._undo_fatal(actor_id, campaign_id, entry, group, reason)
        receipt_only = ev.kind == ek.HP_HIT and self.conn.execute(
            f"SELECT 1 FROM campaign_events e WHERE e.event_id=? AND {RECEIPT_ONLY}", (ev.id,)).fetchone() is not None
        if (ev.kind == ek.HP_HIT and not receipt_only) or (ev.kind in (ek.RESOURCE, RECOVERY_EVENT) and ev.field == "hp"):
            from cocbot.pulp.states import later_lines      # hit points are reverted newest first
            later = later_lines(self.conn, campaign_id, ev.investigator_id, ev.id)
            if later:
                raise InvalidState(self._newest_first(campaign_id, entry.investigator.name, later))
        self._con_zero_revert(campaign_id, ev)
        cause = self._unfit_removal_cause(campaign_id, ev)
        if cause is not None:       # the hit points go back first, and the mark with them
            return self.revert(actor_id, campaign_id, cause, reason)
        san_change = None
        capped_out = False
        with self._tx():
            if ev.field == "hp" and not self.conn.in_transaction:
                self.conn.execute("BEGIN IMMEDIATE")
            expected = ev.new_value
            linked = refund = None
            if (ev.field == "san" and ev.kind == ek.RESOURCE) or ev.belief_source is not None:
                if not self.conn.in_transaction:
                    self.conn.execute("BEGIN IMMEDIATE")
                if self._event(campaign_id, ev.id).reverted_by_event_id is not None:
                    raise InvalidState(Msg("already_reverted"))
                if ev.belief_source is None:
                    from cocbot.campaigns.belief import linked_changes
                    linked, refund, expected = linked_changes(self, campaign_id, ev)
                    self.last_linked_belief = linked
            if ev.mp_before:
                current_mp = self._participant(campaign_id, ev.investigator_id).mp
                if current_mp != 0:
                    raise InvalidState(Msg("changed_since", field="MP", current=current_mp, expected=0))
                self._set_value(campaign_id, ev.investigator_id, "mp", ev.mp_before, actor_id)
            if ev.belief_source is not None or linked:
                # Do not undo a subsequent correction of belief.
                if not self.later_belief(ev.investigator_id, linked or ev.id):
                    touch(self.conn, ev.investigator_id)
                    self.conn.execute("UPDATE investigators SET believer=0 WHERE investigator_id=?", (ev.investigator_id,))
                    self.last_belief_restored = True
            if ev.kind == ek.KEEPER_TALENT:
                from cocbot.campaigns.keeper_talents import revert
                new_id = revert(self, actor_id, ev, reason)
            elif ev.kind == ek.UNDERSTANDING_USED:
                from cocbot.pulp.understanding import restore
                new_id = restore(self, actor_id, ev, reason)
            elif ev.kind == ek.LUCK_POW_GAIN:
                from cocbot.rolls.luck_pow import revert
                new_id = revert(self, actor_id, ev, reason)
            elif ev.kind == ek.BELIEF:
                if not self.last_belief_restored:
                    raise InvalidState(Msg("fx17c3_stale"))
                new_id = self._log(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "believer", 1, 0,
                                   reason, reverts=ev.id)
            elif ev.kind in (ek.RESOURCE, RECOVERY_EVENT, SAN_OUTSIDE_DAY):      # a Luck recovery's gain too
                p = self._participant(campaign_id, ev.investigator_id)
                current = getattr(p, ev.field)
                if str(current) != expected:
                    raise InvalidState(self._mythos_way(Msg("changed_since", field=ev.field.upper(), current=current,
                                                            expected=expected), ev))
                old = None if ev.old_value in (None, "None") else int(ev.old_value)
                maximum = resource_max(self._view(p), ev.field)
                if old is not None and maximum is not None and ev.field != "mp":     # never above a
                    if ev.field == "san" and ev.kind == ek.RESOURCE and old > maximum:
                        maximum = self._san_max_after_revert(actor_id, ev, current, old, linked, refund)
                    capped_out = old > maximum and maximum == current
                    old = min(old, maximum)     # lowered maximum; magic points may stand above it
                source = None
                if ev.field == "san" and ev.kind == ek.RESOURCE and ev.ref_id:
                    # Undoing a Luck refund restores the original loss as the cause of hardening.
                    from cocbot.campaigns.sanity_day import _loss_of_give_back
                    source = _loss_of_give_back(self.conn, ev.ref_id)
                if ev.field == "hp":
                    from cocbot.campaigns.hits import change
                    new_id = change(self, campaign_id, ev.investigator_id, actor_id, "revert",
                                    current, old, reason=reason, reverts=ev.id).event
                else:
                    self._set_value(campaign_id, ev.investigator_id, ev.field, old, actor_id, source=source)
                    new_id = self._log(campaign_id, actor_id, ek.REVERT, ev.investigator_id, ev.field, current, old,
                                       reason, reverts=ev.id)
                if ev.field == "san" and ev.kind != ek.RESOURCE and old is not None:
                    # Sanity 0 holds Permanently insane (p. 156), once (a resource line's revert
                    # is settled by sanity_day.settle_in_tx below). Set only when not held (no
                    # second line); Sanity above 0 again takes back the mark the bot set for the reverted line
                    self.last_withdrawn = self._permanent_after_revert(actor_id, campaign_id, ev, new_id, old,
                                                                       entry.investigator.name)
                if ev.field == "hp":                    # the states the reverted change set go with it
                    from cocbot.pulp.states import after_revert
                    self.last_states = after_revert(self, campaign_id, ev.investigator_id, ev.id, current, old,
                                                    actor_id)
                elif ev.field == "san" and ev.kind == ek.RESOURCE and ev.old_value not in (None, "None") \
                        and current is not None \
                        and int(current) != int(ev.old_value):     # the change as made, whatever the maximum allows now
                    san_change = int(current) > int(ev.old_value)  # settled once it is marked reverted (below)
            elif ev.kind == ek.HP_HIT:
                from cocbot.pulp.states import after_revert
                new_id = self._log(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "hit", ev.new_value, None,
                                   reason, reverts=ev.id)
                if not receipt_only:
                    self.last_states = after_revert(self, campaign_id, ev.investigator_id, ev.id, None, None, actor_id)
            elif ev.kind == ek.CONDITION_ADD:
                n = self.conn.execute("UPDATE campaign_conditions SET removed_by=?, "
                                      "removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                                      "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), ev.ref_id)).rowcount
                if not n:
                    raise InvalidState(Msg("changed_since_condition"))
                new_id = self._log(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "condition", ev.new_value,
                                   None, reason, ref_id=ev.ref_id, reverts=ev.id)
            else:  # condition_remove
                from cocbot.campaigns import sanity_day as SD
                if not self.conn.in_transaction:
                    self.conn.execute("BEGIN IMMEDIATE")
                ev = self._event(campaign_id, ev.id)
                if ev.reverted_by_event_id is not None:
                    raise InvalidState(Msg("already_reverted"))
                active = self.entry(actor_id, campaign_id, ev.investigator_id).conditions
                k = self.conn.execute("SELECT state_key, bot_key FROM campaign_conditions WHERE condition_id=? "
                                      "AND campaign_id=? AND investigator_id=? AND removed_at IS NOT NULL",
                                      (ev.ref_id, campaign_id, ev.investigator_id)).fetchone()
                if k is None:
                    raise InvalidState(Msg("changed_since_condition"))
                if k[1] in (SD.TEMPORARY, SD.INDEFINITE, SD.PERMANENT):
                    if not SD.can_restore(self.conn, campaign_id, ev.investigator_id, ev.ref_id):
                        raise InvalidState(Msg("fx18f4_cause_gone"))
                    if k[1] != SD.TEMPORARY and any(c.bot_key == k[1] for c in active):
                        raise InvalidState(Msg("changed_since_condition"))
                elif any(c.label.lower() == (ev.old_value or "").lower() for c in active):
                    raise InvalidState(Msg("changed_since_condition"))
                if k[0] == "dying" and any(c.state_key == "dead" for c in active):
                    raise InvalidState(Msg("s1_revert_dying_dead"))     # Dying never comes back beside Dead
                if k[0] == "dead" and any(c.state_key == "dying" for c in active):
                    raise InvalidState(Msg("s1_revert_dead_dying"))     # nor Dead beside Dying
                from cocbot.pulp.states import mark_back_refusal        # nor a mark that does not fit
                why = mark_back_refusal(self, campaign_id, ev.investigator_id, k[0])
                if why is not None:
                    raise InvalidState(why)
                self.conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL "
                                  "WHERE condition_id=?", (ev.ref_id,))
                if k[0] == "dead":
                    from cocbot.pulp.psychic import close_pending
                    close_pending(self.conn, campaign_id, ev.investigator_id, actor_id)
                new_id = self._log(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "condition", None,
                                   ev.old_value, reason, ref_id=ev.ref_id, reverts=ev.id)
            self.conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id IN (?,?,?)",
                              (new_id, ev.id, linked, refund))
            if ev.mp_before is not None:
                self.conn.execute("UPDATE campaign_events SET mp_before=? WHERE event_id=?", (ev.mp_before, new_id))
            if san_change is not None:  # the day's insanities after the revert (raised: a gain undone)
                from cocbot.campaigns.sanity_day import settle_in_tx
                self.last_withdrawn = settle_in_tx(self, actor_id, campaign_id, ev.investigator_id, ev.id,
                                                   raised=san_change)
            if ev.field == "san":
                from cocbot.campaigns.hardened import undo_source
                self.last_hardened_withdrawn = undo_source(self, campaign_id, ev.investigator_id, actor_id, ev.id)
                if linked and undo_source(self, campaign_id, ev.investigator_id, actor_id, linked):
                    self.last_hardened_withdrawn = True
            # An unchanged number can still undo a wound, a day's SAN loss or a linked change.
            # Decide after settlement so refusing rolls back only a truly empty restoration.
            settled = self.last_withdrawn
            san_restored = settled and (settled.earlier is None or settled.withdrawn or settled.set_now)
            if capped_out and not (self.last_states or san_restored or self.last_hardened_withdrawn
                                   or self.last_belief_restored or linked or refund or ev.mp_before):
                raise InvalidState(Msg("revert_restore_maximum", field=ev.field.upper()))
        self.last_arrived_kept = self._arrived_kept(campaign_id, ev)
        return self._event(campaign_id, new_id)  # type: ignore[return-value]

    def _san_max_after_revert(self, actor_id, ev, current, old, linked, refund):
        """Preview settlement only when the current cap would cut the refund.

        Settlement reads the reversal from History and can return Mythos for any
        withdrawal that day. Roll the preview back so only the final amount is logged.
        """
        from cocbot.campaigns.sanity_day import settle_in_tx
        cid, iid = ev.campaign_id, ev.investigator_id
        self.conn.execute("SAVEPOINT sanity_ceiling")
        try:
            self._set_value(cid, iid, "san", old, actor_id)
            preview = self._log(cid, actor_id, ek.REVERT, iid, "san", current, old, reverts=ev.id)
            self.conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id IN (?,?,?)",
                              (preview, ev.id, linked, refund))
            settle_in_tx(self, actor_id, cid, iid, ev.id)
            return resource_max(self._view(self._participant(cid, iid)), "san")
        finally:
            self.conn.execute("ROLLBACK TO sanity_ceiling")
            self.conn.execute("RELEASE sanity_ceiling")

    def _arrived_kept(self, campaign_id: int, ev: Event) -> tuple:
        """A reverted line from before the investigator's latest join leaves the marks that arrived with
        that join (they are not this campaign's history's to undo): those held now, for the reply to name."""
        if ev.investigator_id is None:
            return ()
        r = self.conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
                              f"kind='{ek.JOIN}'", (int(campaign_id), int(ev.investigator_id))).fetchone()
        if r is None or r[0] is None or int(ev.id) > int(r[0]):
            return ()
        from cocbot.campaigns.carried import arrived_held
        return tuple(arrived_held(self.conn, campaign_id, ev.investigator_id))

    def _con_zero_revert(self, campaign_id: int, ev: Event) -> None:
        """While the investigator's CON is 0 (dead, Keeper Rulebook p. 37), a revert that would raise
        their hit points or remove Dead (the hit that set it, or the mark's own line) is refused in words
        (states.con_zero_refusal): set CON back first."""
        from cocbot.pulp.states import DEAD, con_zero_refusal, held
        why = con_zero_refusal(self, campaign_id, ev.investigator_id)
        if why is None:
            return
        raises = False
        if ev.field == "hp" and ev.kind in (ek.RESOURCE, RECOVERY_EVENT):
            try:
                raises = int(ev.old_value) > int(ev.new_value)
            except (TypeError, ValueError):
                raises = False
        dead = held(self.conn, campaign_id, ev.investigator_id).get(DEAD)
        removes = dead is not None and (dead.source == ev.id or (ev.kind == ek.CONDITION_ADD and ev.ref_id is not None
                                                                 and int(ev.ref_id) == dead.condition_id))
        if raises or removes:
            raise InvalidState(why)

    def _permanent_after_revert(self, actor_id: object, campaign_id: int, ev: Event, new_id: int, san: int,
                                name: str):
        """After reverting a SAN line other than a game day's (self-help, a Keeper's change): at
        Sanity 0, Permanently insane is set unless it is held already; above 0, the Permanently insane the bot set for
        that line (its event's ref_id) and still held is withdrawn, any other stays. The revert's post reads what was
        done from the Settled returned (sanity_news.withdrawn_lines; set_now is not used for this, so no bout is
        offered for a downtime line). None when nothing changed."""
        from cocbot.campaigns import sanity_day as SD
        iid = int(ev.investigator_id)       # type: ignore[arg-type]
        withdrawn, set_now = [], []
        if san <= 0:
            held = self.conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                                     "bot_key=? AND removed_at IS NULL", (int(campaign_id), iid, SD.PERMANENT)).fetchone()
            if held is None:
                set_now.append(SD._set(self, actor_id, campaign_id, iid, SD.PERMANENT, render("s2_cond_permanent", "en"),
                                       new_id, True))
        else:
            for ins, label, cond in self.conn.execute(
                    "SELECT e.event_id, e.new_value, c.condition_id FROM campaign_events e JOIN campaign_conditions c ON "
                    "CAST(c.condition_id AS TEXT) = e.old_value WHERE e.campaign_id=? AND e.investigator_id=? AND "
                    "e.kind=? AND e.field=? AND e.ref_id=? AND c.removed_at IS NULL",
                    (int(campaign_id), iid, ek.SANITY_INSANITY, SD.PERMANENT, int(ev.id))).fetchall():
                withdrawn.append(SD._withdraw(self, actor_id, campaign_id, iid, int(ins), SD.PERMANENT, label, int(cond)))
        if not withdrawn and not set_now:
            return None
        self.last_permanent_set = bool(set_now)
        return SD.Settled(name, tuple(withdrawn), (), (), SD.day_state(self.conn, campaign_id, iid))

    def _unfit_removal_cause(self, campaign_id: int, ev: Event) -> Optional[int]:
        """A wound mark's removal that cannot be reverted alone because the mark would not fit the
        hit points now (a 7e First Aid's Dying removed at 1 hit point), written by a hit-point change that still stands
        and could be reverted now: that change's line (reverting it sets the hit points back and puts the mark back
        with it). None otherwise (the removal is reverted, or refused, as before)."""
        if ev.kind != ek.CONDITION_REMOVE or ev.ref_id is None or not str(ev.new_value or "").isdigit():
            return None
        from cocbot.pulp.states import later_lines, mark_back_refusal
        k = self.conn.execute("SELECT state_key FROM campaign_conditions WHERE condition_id=?", (ev.ref_id,)).fetchone()
        if k is None or k[0] is None or mark_back_refusal(self, campaign_id, ev.investigator_id, k[0]) is None:
            return None
        cause = self._event(campaign_id, int(ev.new_value))
        if (cause is None or cause.investigator_id != ev.investigator_id or cause.kind != ek.RESOURCE
                or cause.field != "hp" or cause.reverted_by_event_id is not None or not cause.revertible):
            return None
        if later_lines(self.conn, campaign_id, ev.investigator_id, cause.id):
            return None
        return int(cause.id)

    def _mythos_way(self, refusal: Msg, ev: Event) -> Msg:
        """A refusal on a line before (or of) a Mythos gain that set Permanently insane says the way out."""
        from cocbot.campaigns.sanity_day import mythos_zero
        if ev.investigator_id is None or not mythos_zero(self.conn, ev.investigator_id, ev.id):
            return refusal
        return Msg("fx3_refused_way", refusal={c: localize(refusal, c) for c in ("en", "zh")},
                   way={c: render("fx3_mythos_way", c) for c in ("en", "zh")})

    NEWEST_FIRST_SHOWN = 3      # the later lines a refused revert names, at most (3, so one
    NEWEST_LINE_MAX = 160       # message holds the refusal in every language setting); each line cut to this

    def _stuck_line(self, campaign_id: int, ev: Event) -> Optional[str]:
        """Why a later line standing in the way cannot itself be reverted through History (None: it can):
        "avoid_death" for Avoiding Certain Death's hit points, "fixed" for any other line no revert undoes (Pulp
        healing). A line refused only now (a mark's removal that does not fit yet) is not one of them."""
        if ev.kind == ek.PULP_HP:
            r = self.conn.execute("SELECT kind FROM pulp_events WHERE event_id=?", (ev.ref_id,)).fetchone() \
                if ev.ref_id is not None else None
            return "avoid_death" if r is not None and r[0] == "avoid_death" else "fixed"
        if not ev.revertible:
            return "fixed"
        return None

    def _newest_first(self, campaign_id: int, name: str, later: Sequence[int]) -> Msg:
        """The refusal of a hit-point revert while later lines stand: the line to revert next and a few more as History
        shows them (newest first, at most NEWEST_FIRST_SHOWN, each cut to NEWEST_LINE_MAX, then how many more), and what
        to do. When one of them cannot be reverted, it is named alone and the way round is /keeper adjust."""
        from cocbot.ui.keeper_text import event_line
        events = [e for e in (self._event(campaign_id, i) for i in later) if e is not None]
        stuck = [(e, why) for e, why in ((e, self._stuck_line(campaign_id, e)) for e in events) if why]
        if stuck and stuck[0][0] is not events[0]:     # only the newest line decides; it is reverted next
            stuck = []

        def cut(text: str) -> str:
            if len(text) <= self.NEWEST_LINE_MAX:
                return text
            text = text[:timestamp_boundary(text, self.NEWEST_LINE_MAX - 1)] + "…"
            return text + ("_" if text.count("_") % 2 else "")      # an italic reason cut short is still closed
        if stuck:
            e, _ = stuck[0]
            luck = any(why == "avoid_death" for _, why in stuck)
            return Msg("fx2_newest_stuck", name=name, line={c: cut(event_line(e, c)) for c in ("en", "zh")},
                       luck={c: ("\n" + render("fx2_newest_stuck_luck", c)) if luck else "" for c in ("en", "zh")})
        shown = events[:self.NEWEST_FIRST_SHOWN]
        lines = {}
        for c in ("en", "zh"):
            text = "\n".join(f"- {cut(event_line(e, c))}" for e in shown)
            if len(later) > len(shown):
                text += "\n" + render("fx_x_newest_more", c, n=len(later) - len(shown))
            lines[c] = text
        return Msg("fx_x_newest_first", name=name, lines=lines)

    # --- rules ---------------------------------------------------------------------------------
    def rules(self, actor_id: object, campaign_id: int) -> Tuple[int, CampaignRules]:
        self.get(actor_id, campaign_id)
        return self._rules(campaign_id)

    def _rules(self, campaign_id: int) -> Tuple[int, CampaignRules]:
        return latest_rules(self.conn, campaign_id)

    def channel_rules(self, campaign_id: int) -> Tuple[int, CampaignRules]:
        """Rules applied to every roll made in the campaign's channels (no member data exposed)."""
        return self._rules(campaign_id)

    def set_rules(self, actor_id: object, campaign_id: int, **changes: object) -> Tuple[int, CampaignRules]:
        self._require(campaign_id, actor_id, (ROLE_KEEPER,))
        version, current = self._rules(campaign_id)
        explicit = {k: v for k, v in changes.items() if v is not None}
        if explicit.get("roll_visibility") == "private":    # retired; a stored private rule reads as public
            raise ValidationError(Msg("kv_rules_private_retired"))
        try:
            new = validate({**dataclasses.asdict(current), **explicit})
        except RulesError as e:
            raise ValidationError(e.args[0]) from None
        if new.ruleset == PULP and current.ruleset != PULP and "luck_spending" not in explicit:
            # Luck spending is a core Pulp rule (docs/PULP.md 2.1, book p. 60)
            new = dataclasses.replace(new, luck_spending=True)
        if new == current:
            return version, current
        if (new.ruleset, new.allow_other_ruleset) != (current.ruleset, current.allow_other_ruleset) \
                and not new.allow_other_ruleset:
            others = [inv for inv in (repo.get(self.conn, p.investigator_id)
                                      for p in self.active_participants(campaign_id))
                      if inv is not None and inv.ruleset != new.ruleset]
            if others:
                raise InvalidState(Msg("rules_ruleset_mixed", ruleset=new.ruleset,
                                       who=", ".join(inv.name for inv in others)))
        self.last_marks_removed, self.last_unfit = (), []
        self.last_hardened = []
        with self._tx():
            self.conn.execute("INSERT INTO campaign_rules (campaign_id, version, rules_json, created_by) "
                              "VALUES (?, ?, ?, ?)", (int(campaign_id), version + 1, new.to_json(), str(actor_id)))
            self._log(campaign_id, actor_id, ek.RULES, field="rules", old=current.to_json(), new=new.to_json())
            if new.ruleset != current.ruleset:          # no mark the new ruleset has no rules for stays
                from cocbot.pulp.states import drop_unfit_all, ruleset_changed
                self.last_marks_removed = ruleset_changed(self, campaign_id, new.ruleset, actor_id)
                self.last_unfit = drop_unfit_all(self, campaign_id, actor_id)     # either way
            if new.mythos_hardened and not current.mythos_hardened:     # the condition read now
                from cocbot.campaigns.hardened import check_all
                self.last_hardened = check_all(self, campaign_id, actor_id)
        return version + 1, new

    last_marks_removed: Tuple[str, ...] = ()
    last_hardened: list = []    # the participants the option, switched on, marked Mythos Hardened
    last_unfit: list = []       # (name, hit points, keys) of the marks a ruleset change left unfit

    # --- campaign context for players ------------------------------------------------------------
    def context(self, user_id: object, channel_id: Optional[object]) -> Optional[CampaignContext]:
        """Campaign context when ``user_id`` plays in the campaign linked to ``channel_id``."""
        return self.participant_context(user_id, self.campaign_for_channel(channel_id))

    def participant_context(self, user_id: object, camp: Optional[Campaign]) -> Optional[CampaignContext]:
        if camp is None or camp.status != "active" or self.role_of(camp.id, user_id) != ROLE_PLAYER:
            return None
        p = self._active_participant_of_user(camp.id, user_id)
        if p is None:
            return None
        inv = repo.get(self.conn, p.investigator_id)
        if inv is None or inv.is_archived or inv.owner_user_id != str(user_id):
            return None
        version, rules = self._rules(camp.id)
        return CampaignContext(camp, campaign_view(inv, p), p, rules, version)

    # --- making a character for a campaign (docs/PULP.md "Making a character for a campaign") -------------
    def creation_campaigns(self, user_id: object, guild_id: Optional[object]) -> List[CreationCampaign]:
        """The campaigns ``user_id`` may make a character for, here (cocbot.campaigns.creation.choosable_campaigns)."""
        return choosable_campaigns(self.conn, user_id, guild_id)

    def creation_view(self, campaign_id: Optional[int]) -> Optional[CreationCampaign]:
        """What creation reads of one campaign (name, ruleset and whether it allows others, cap, talents), for a
        player who need not be a member; None when it is gone or archived. Nothing else of it is exposed."""
        return campaign_for_creation(self.conn, campaign_id)

    def set_creation_campaign(self, actor_id: object, investigator_id: int, campaign_id: Optional[int],
                              guild_id: Optional[object] = None, expect_rev: Optional[int] = None) -> Investigator:
        """The campaign a draft is made for (None: no campaign). Drafts only, the owner only; a campaign the player
        may not choose here (not in creation_campaigns for this server and player) is refused. It changes no
        ruleset: the screen says so when the campaign plays another one. Compares the revision first."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("not_draft"))
            cid = None if campaign_id is None else int(campaign_id)
            if cid is not None and cid not in {c.id for c in choosable_campaigns(self.conn, actor_id, guild_id)}:
                raise NotFound(Msg("ha_campaign_not_choosable"))
            if cid == inv.creation_campaign_id:
                self.conn.rollback()                  # the campaign it has already: nothing to write
                return inv
            repo.update(self.conn, inv.id, {"creation_campaign_id": cid})
            self.conn.commit()
        return self.investigators.get(actor_id, inv.id)

    def participations(self, investigator_id: int) -> List[Campaign]:
        rows = self.conn.execute("SELECT campaign_id FROM campaign_investigators WHERE investigator_id=? "
                                 "AND status='active'", (int(investigator_id),)).fetchall()
        return [self._campaign(int(r[0])) for r in rows]  # type: ignore[misc]

    def record_roll(self, ctx: CampaignContext, summary: str, roll_id: Optional[int] = None,
                    commit: bool = True) -> int:
        """Private rolls are logged (with their roll ID) so the Keepers can see them in the history."""
        if not commit:
            return self._log(ctx.campaign.id, ctx.participant.user_id, ek.ROLL, ctx.participant.investigator_id,
                             "roll", None, summary[:200], ref_id=roll_id)
        with self._tx():
            return self._log(ctx.campaign.id, ctx.participant.user_id, ek.ROLL, ctx.participant.investigator_id,
                             "roll", None, summary[:200], ref_id=roll_id)

    def participant_luck(self, campaign_id: int, investigator_id: int, user_id: object) -> Optional[int]:
        """The investigator's Luck while it is ``user_id``'s own active participant here (None if not participating)."""
        r = self.conn.execute("SELECT i.luck FROM campaign_investigators ci JOIN investigators i "
                              "ON i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? "
                              "AND ci.investigator_id=? AND ci.user_id=? AND ci.status='active'",
                              (int(campaign_id), int(investigator_id), str(user_id))).fetchone()
        return None if r is None else r[0]

    def spend_luck_in_tx(self, user_id: object, campaign_id: int, investigator_id: int, amount: int,
                         expected_luck: int, roll_id: int, reason: Optional[str] = None) -> int:
        """Deduct the investigator's Luck for a Luck spend on a campaign roll. Runs inside the caller's transaction.

        The update only applies if Luck still equals ``expected_luck``; otherwise
        nothing changes and the caller rolls back. Logged as ``luck_spend``,
        which is not Keeper-revertible because the roll result depends on it.
        """
        cur = self.conn.execute(
            "UPDATE investigators SET luck=luck-?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            "WHERE investigator_id=? AND luck=? AND luck>=? AND EXISTS (SELECT 1 FROM campaign_investigators "
            "WHERE campaign_id=? AND investigator_id=? AND user_id=? AND status='active')",
            (int(amount), int(investigator_id), int(expected_luck), int(amount), int(campaign_id),
             int(investigator_id), str(user_id)))
        if cur.rowcount != 1:
            raise InvalidState(Msg("luck_changed"))
        new = int(expected_luck) - int(amount)
        self._log(campaign_id, user_id, ek.LUCK_SPEND, investigator_id, "luck", expected_luck, new, reason,
                  ref_id=int(roll_id))      # a combined roll's verdict after it, as its post says
        return new

    def active_participants(self, campaign_id: int) -> List[Participant]:
        """Internal read: active participants in join order (callers have already authorized)."""
        rows = self.conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                                 "AND status='active' ORDER BY utc_epoch(joined_at) NULLS LAST, investigator_id", (int(campaign_id),)).fetchall()
        return [self._participant(campaign_id, int(r[0])) for r in rows]  # type: ignore[misc]

    def require_keeper(self, actor_id: object, campaign_id: int) -> Campaign:
        """The campaign, if ``actor_id`` is one of its active Keepers (primary or assistant)."""
        return self._require(campaign_id, actor_id, KEEPER_ROLES)[0]

    def pulp_change_in_tx(self, actor_id: object, campaign_id: int, investigator_id: int, kind: str,
                          luck_before: int, luck_after: int, hp_before: Optional[int] = None,
                          hp_after: Optional[int] = None, pulp_event_id: Optional[int] = None) -> None:
        """Apply a Pulp action's Luck and hit points to the participating investigator (docs/PULP.md 2.2-2.6, 2.9). Runs
        inside the caller's transaction, like ``spend_luck_in_tx``.

        Applies only while the participant is active and its Luck still equals
        ``luck_before``; otherwise nothing changes and the caller rolls back. Logged as
        ``pulp_<kind>`` (Luck) and ``pulp_hp`` (hit points, when they change), with the
        ``pulp_events`` row as ref_id; not Keeper-revertible (the action has been applied at the table), except a
        Luck recovery's gain (``RECOVERY_EVENT``): no roll depends on it, so a mistaken run can be set back.
        """
        if kind == "avoid_death" or (hp_after is not None and hp_before is not None and hp_after > hp_before):
            from cocbot.pulp.states import con_zero_refusal     # CON 0 is death
            why = con_zero_refusal(self, campaign_id, investigator_id)
            if why is not None:
                raise InvalidState(why)
        sets, args = ["luck=?"], [int(luck_after)]
        cur = self.conn.execute(
            f"UPDATE investigators SET {', '.join(sets)}, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            f"WHERE investigator_id=? AND luck=? AND EXISTS (SELECT 1 FROM campaign_investigators "
            f"WHERE campaign_id=? AND investigator_id=? AND status='active')",
            (*args, int(investigator_id), int(luck_before), int(campaign_id), int(investigator_id)))
        if cur.rowcount != 1:
            raise InvalidState(Msg("luck_changed"))
        if luck_after != luck_before:
            self._log(campaign_id, actor_id, ek.PULP_LUCK[kind], investigator_id, "luck", luck_before, luck_after, None,
                      ref_id=pulp_event_id)
        ev = None
        if hp_after is not None and hp_after != hp_before:
            from cocbot.campaigns.hits import change
            ev = change(self, campaign_id, investigator_id, actor_id, "pulp", hp_before, hp_after,
                        ref=pulp_event_id).event
        if kind == "avoid_death":                       # Avoiding Certain Death ends Dead too
            from cocbot.pulp.states import after_avoid_death
            self.last_states = after_avoid_death(self, campaign_id, investigator_id, hp_before,
                                                 hp_after if hp_after is not None else hp_before, actor_id, ev)
        elif ev is not None:
            from cocbot.pulp.states import after_hp     # a gain above 0 ends Dying
            self.last_states = after_hp(self, campaign_id, investigator_id, hp_before, hp_after, None, actor_id, ev)


class _Transaction:
    """Commit on success, roll back on any exception (the service's unit of work)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self.conn.commit()
        else:
            self.conn.rollback()
        return False


__all__ = ["Campaign", "CampaignContext", "CampaignService", "Condition", "Event", "Forbidden", "KEEPER_ROLES",
           "Member", "Participant", "RESOURCES", "ResourceChange", "RosterEntry", "campaign_view",
           "resource_max", "resource_value"]
