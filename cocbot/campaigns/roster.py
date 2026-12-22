"""Campaign creation, channel links, the roster, join checks and versioned rules."""
from __future__ import annotations

import dataclasses
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.campaigns.creation import CreationCampaign, campaign_for_creation, choosable_campaigns, latest_rules
from cocbot.campaigns.membership import (
    Campaign,
    KEEPER_ROLES,
    Member,
    Membership,
    Participant,
    ROLE_ASSISTANT,
    ROLE_KEEPER,
    ROLE_PLAYER,
    campaign_view,
)
from cocbot.campaigns.rules import CampaignRules, RAW_PROFILE, RulesError, validate
from cocbot.characters.collection import check_current, touch
from cocbot.characters.models import Investigator, STATUS_DRAFT, STATUS_READY
from cocbot.characters.skill_bases import skill_bases
from cocbot.db import repo_investigators as repo
from engine.storage.channel_links import linked_channel
from engine.errors import InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.rulesets import PULP, default_ruleset
from cocbot.specializations import names_for


MAX_CONDITIONS = 10
CONDITION_MAX_LEN = 40
REASON_MAX_LEN = 200
NAME_MAX_LEN = 80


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


class CampaignRoster(Membership):
    """Manage the roster and log changes on the membership connection. No subclass methods are needed."""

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

    def campaign_for_channel(self, channel_id: Optional[object], *, parent_id=None) -> Optional[Campaign]:
        r = linked_channel(self.conn, channel_id, parent_id)
        return self._campaign(int(r[0])) if r else None

    def channels(self, actor_id: object, campaign_id: int) -> List[str]:
        self.get(actor_id, campaign_id)
        return self.linked_channels(campaign_id)

    def linked_channels(self, campaign_id: int) -> List[str]:
        """The campaign's channels in the order they were linked. No role check: `/campaign info` shows them."""
        return [r[0] for r in self.conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                                "ORDER BY utc_epoch(added_at) NULLS LAST, rowid", (int(campaign_id),))]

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

    last_states: tuple = ()     # the states the last adjust, revert or Pulp HP change set or removed
    last_join_hardened: Optional[int] = None    # the investigator the last join marked Mythos Hardened
    last_arrival = None         # what the last join set from the marks carried (carried.Arrival)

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
