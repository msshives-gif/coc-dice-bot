"""What character creation reads of a campaign (docs/PULP.md "Making a character for a campaign").

A draft may be made for a campaign (``investigators.creation_campaign_id``, chosen at /character create and on
the draft's Campaign screen). Creation then follows three of that campaign's rules, read here when they are
used, never copied onto the investigator, so a Keeper's change shows on the next screen: its ruleset (and whether
it allows others), its cap on starting skill values (``CampaignRules.skill_cap``) and, for a Pulp campaign, its
number of talents (``pulp_talents``). Nothing else of the campaign is exposed, and the player need not be a
member (the rules are read without the membership check of ``CampaignService.rules``).

Reads only; it imports no service, so the creation rules (cocbot.occupations.service) can use it.
"""
from __future__ import annotations

import sqlite3
import dataclasses
from collections.abc import Mapping
from functools import cached_property
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.campaigns.rules import RAW_PROFILE, STANDALONE_PROFILE, CampaignRules, from_json, standalone_profile
from engine.storage.channel_links import linked_channel
from cocbot.characters.creation_log import log_enabled
from cocbot.characters.models import STATUS_DRAFT
from cocbot.rulesets import PULP, normalize
from engine.text import limits, refusals
from engine.text.i18n import Msg, localize
from engine.text.post_text import escape_typed
from engine.storage import campaigns
from engine.errors import NotFound
from engine.table.contracts import Value, Values
from engine.table.records import Rules
from cocbot.db import repo_investigators as repo


@dataclass(frozen=True)
class CreationCampaign:
    """The parts of a campaign that character creation follows."""
    id: int
    name: str
    ruleset: str
    allow_other_ruleset: bool
    skill_cap: int              # 0 = no cap
    pulp_talents: int
    packages: bool = True       # experience packages allowed (CampaignRules.experience_packages)
    age_modifiers: bool = True  # the age table applies at creation (CampaignRules.age_modifiers)
    low_hp: bool = False        # low-pulp hit points (CampaignRules.pulp_low_hp)

    def accepts(self, ruleset: str) -> bool:
        """Whether a hero of ``ruleset`` may play in it (the same rule as joining: CampaignService._ruleset_gate)."""
        return ruleset == self.ruleset or self.allow_other_ruleset


@dataclass(frozen=True)
class CreationRules:
    """For one investigator: the campaign it is made for (None: none, or the campaign is gone or archived), the
    cap on starting skills in force (None: no cap) and the number of talents the campaign decides (None: the
    hero's own setting decides)."""
    campaign: Optional[CreationCampaign]
    cap: Optional[int]
    talents: Optional[int]


NO_CAMPAIGN = CreationRules(None, None, None)


def latest_rules(conn: sqlite3.Connection, campaign_id: int) -> Tuple[int, CampaignRules]:
    """The rules in force: the latest version (version 0 and the RAW profile when there is no row)."""
    r = campaigns.latest_settings(conn, campaign_id)
    if r is None:  # pragma: no cover - created with every campaign
        return 0, RAW_PROFILE
    return int(r[0]), dataclasses.replace(from_json(r[1]), creation_log=log_enabled(conn, campaign_id))


class _StoredProfile(Mapping):
    """Hold the locked snapshot. Departure and permission checks need only its version."""

    def __init__(self, encoded):
        self.encoded = encoded

    @cached_property
    def decoded(self):
        return dataclasses.asdict(from_json(self.encoded))

    def __getitem__(self, key):
        return self.decoded[key]

    def __iter__(self):
        return iter(self.decoded)

    def __len__(self):
        return len(self.decoded)


def rules_in_force(tx, campaign, character):
    if campaign is not None:
        row = campaigns.latest_settings(tx, campaign)
        if row is not None:
            return Rules(_StoredProfile(row[1]), int(row[0]))
        version, profile = 0, RAW_PROFILE
    elif character is not None:
        variant, = tx.execute("SELECT variant FROM characters WHERE character_id=?", (character,)).fetchone()
        version, profile = 0, standalone_profile(variant)
    else:
        version, profile = 0, STANDALONE_PROFILE
    return Rules(dataclasses.asdict(profile), version)


def campaign_for_creation(conn: sqlite3.Connection, campaign_id: Optional[int]) -> Optional[CreationCampaign]:
    """The active campaign ``campaign_id`` as creation sees it; None when there is none, or it is archived."""
    if campaign_id is None:
        return None
    row = conn.execute("SELECT campaign_id, name FROM campaigns WHERE campaign_id=? AND status='active'",
                       (int(campaign_id),)).fetchone()
    if row is None:
        return None
    _, rules = latest_rules(conn, int(row[0]))
    return _campaign(int(row[0]), row[1], rules)


def _campaign(cid, name, rules):
    return CreationCampaign(cid, name, rules.ruleset, rules.allow_other_ruleset, rules.skill_cap,
                            rules.pulp_talents, rules.experience_packages, rules.age_modifiers, rules.pulp_low_hp)


def choosable_campaigns(conn: sqlite3.Connection, user_id: object,
                        guild_id: Optional[object]) -> List[CreationCampaign]:
    """The campaigns ``user_id`` may make a character for: the active campaigns with a channel linked in server
    ``guild_id`` (none in a direct message), and the active campaigns where the user is an invited or active
    member (any server, or a direct message). Ordered by name, each once."""
    rows = conn.execute(
        "SELECT c.campaign_id FROM campaigns c WHERE c.status='active' AND ("
        " (? IS NOT NULL AND EXISTS (SELECT 1 FROM campaign_channels ch WHERE ch.campaign_id=c.campaign_id"
        "  AND ch.guild_id=?))"
        " OR EXISTS (SELECT 1 FROM campaign_members m WHERE m.campaign_id=c.campaign_id AND m.user_id=?"
        "  AND m.status IN ('invited', 'active')))"
        " ORDER BY lower(c.name), c.campaign_id",
        (None if guild_id is None else str(guild_id), None if guild_id is None else str(guild_id),
         str(user_id))).fetchall()
    return [c for c in (campaign_for_creation(conn, int(r[0])) for r in rows) if c is not None]


def creation_rules(conn: sqlite3.Connection, inv) -> CreationRules:
    """The one answer, for investigator ``inv``, to "which campaign, which cap, which number of talents": no
    campaign, or a campaign gone or archived -> no campaign, no cap; a cap of 0 -> no cap; the talents number
    only for a Pulp hero made for a Pulp campaign. Read now, from the campaign's rules in force."""
    camp = campaign_for_creation(conn, getattr(inv, "creation_campaign_id", None))
    return _creation_rules(inv, camp)


def join_warning(inv, camp, *, finishing=False, plain=False):
    """Joining checks the profile. Finishing ends the opportunity to switch it."""
    if inv.status == STATUS_DRAFT and camp is not None and not camp.accepts(inv.ruleset):
        name = " ".join(camp.name.split())
        # Leave room for the ruleset on the same line, even with a full-width name.
        room = 14 if name.isascii() else 7
        if room == 14 and sum(ch in "MWwm@%" for ch in name[:14]) > 4:
            room = 9
        name = limits.fit(name, room, separators=())
        if not name.strip(" …"):
            name = f"#{camp.id}"
        return Msg("ha_join_finish" if finishing else "ha_join_ruleset",
                   campaign=name if plain else escape_typed(name),
                   rules=Msg("cr_pulp" if camp.ruleset == PULP else "cr_7e"))
    return None


def draft_notice(conn, inv, lang=None):
    """The same two lines on the sheet, its sections and their pickers."""
    if inv.status == STATUS_DRAFT and inv.creation_campaign_id:
        if warning := join_warning(inv, creation_rules(conn, inv).campaign):
            return localize(warning, lang) if lang else warning
    return ""


def _creation_rules(inv, camp):
    if camp is None:
        return NO_CAMPAIGN
    talents = camp.pulp_talents if inv.ruleset == PULP and camp.ruleset == PULP else None
    return CreationRules(camp, camp.skill_cap or None, talents)


NO_CAMPAIGN_OPTION = "none"      # the "No campaign" entry of /character create's campaign option


@dataclass(frozen=True)
class CreationPlan:
    """What /character create decided before its form opens: the campaign (None: none), the ruleset (None: the
    default ruleset), how many campaigns the player could have chosen here and, when the campaign's ruleset replaced
    the ruleset option, the ruleset that was asked for (None: no override)."""
    campaign: Optional[CreationCampaign]
    ruleset: Optional[str]
    choices: int
    asked: Optional[str] = None


def channel_campaign(conn: sqlite3.Connection, channel_id: Optional[object]) -> Optional[CreationCampaign]:
    """The active campaign linked to the channel (None in a channel no campaign uses, or a direct message)."""
    r = linked_channel(conn, channel_id)
    return campaign_for_creation(conn, int(r[0])) if r else None


def pulp_occupation_fallback(conn, inv, channel_id):
    """A standard draft may preview Pulp-only cards in its Pulp campaign's channel."""
    if inv.status == STATUS_DRAFT and not inv.is_pulp and inv.creation_campaign_id:
        camp = channel_campaign(conn, channel_id)
        return bool(camp and camp.id == inv.creation_campaign_id and camp.ruleset == PULP)
    return False


def plan_creation(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object], channel_id: Optional[object],
                  option: Optional[str], ruleset: Optional[str]) -> CreationPlan:
    """/character create's campaign and ruleset, in this order: (1) the campaign option ("none": no campaign; a
    campaign the player may not choose here is refused); (2) the campaign of the channel the command was used in;
    (3) the only campaign of choosable_campaigns, when there is exactly one; (4) none. The ruleset: the ruleset
    option, else the campaign's, else None (the default). A ruleset option the campaign does not accept (another
    ruleset, and the campaign allows no other) is replaced by the campaign's ruleset, and the plan says
    which ruleset was asked for."""
    listed = choosable_campaigns(conn, user_id, guild_id)
    text = str(option or "").strip()
    if text:
        if text.lower() == NO_CAMPAIGN_OPTION:
            camp = None
        else:
            ref = text.lstrip("#")
            camp = next((c for c in listed if ref.isdecimal() and c.id == int(ref)), None)   # int() takes it
            if camp is None:      # typed, not picked: the name of exactly one campaign here, any case
                named = [c for c in listed if c.name.strip().lower() == text.lower()]
                camp = named[0] if len(named) == 1 else None
            if camp is None:
                raise NotFound(Msg("ha_campaign_not_choosable"))
    else:
        camp = channel_campaign(conn, channel_id) or (listed[0] if len(listed) == 1 else None)
    asked = None
    if ruleset and camp is not None and not camp.accepts(normalize(ruleset)):
        asked, ruleset = normalize(ruleset), camp.ruleset        # the campaign's ruleset wins
    return CreationPlan(camp, ruleset or (camp.ruleset if camp is not None else None), len(listed), asked)


def talents_in_force(conn: sqlite3.Connection, inv, override: Optional[int] = None) -> int:
    """The number of Pulp talents ``inv`` takes at creation: its campaign's ``pulp_talents`` when the
    campaign decides it (creation_rules), else the override or hero's own setting (docs/PULP.md 1.8, 1.20). A finished hero is
    not governed by creation rules: its own stored number, whatever its campaign says now (Finish stores
    the number in force)."""
    if inv.status != STATUS_DRAFT:
        return int(inv.creation_talents)
    return _talents(inv, creation_rules(conn, inv), override)


def _talents(inv, limits, override=None):
    decided = limits.talents
    if decided is not None:
        return int(decided)
    return int(inv.creation_talents if override is None else override)


def creation_talent_problems(conn: sqlite3.Connection, inv, n: int, *, full_review: bool = True):
    """Review and Finish count only Pulp talents chosen at creation, including on imported sheets."""
    from cocbot.db import repo_investigators as repo
    from cocbot.pulp import data, rules
    arch = data.archetype(inv.archetype_key) if inv.archetype_key else None
    bound = talents_bound(conn, inv)
    if not full_review and not bound:
        return rules.missing_required_talents(inv.talents, arch, n), []
    chosen = [k for k, kind, source, _ in repo.load_talents(conn, inv.id)
              if kind == "pulp" and source == "creation"]
    return rules.talent_problems(chosen, arch, n, bound)


def low_hp_in_force(conn: sqlite3.Connection, inv) -> Optional[bool]:
    """Whether a Pulp draft made for a Pulp campaign takes low-pulp hit points, as that campaign says now
    (CampaignRules.pulp_low_hp; Pulp Cthulhu p. 42); None when no campaign decides it (the hero's own setting)."""
    if inv.status != STATUS_DRAFT or inv.ruleset != PULP:
        return None
    return _low_hp(creation_rules(conn, inv))


def _low_hp(limits):
    camp = limits.campaign
    if camp is None or camp.ruleset != PULP:
        return None
    return bool(camp.low_hp)


def hp_in_force(conn: sqlite3.Connection, inv):
    """The investigator with the hit points rule its campaign decides (low_hp_in_force) in place of
    its own, current hit points capped by the maximum that rule gives, as Finish stores them: the one reading the sheet,
    Review, the PDF and Finish share. Unchanged when no campaign decides it (a finished hero, or no campaign)."""
    return _with_hp(inv, low_hp_in_force(conn, inv))


def _with_hp(inv, low):
    if low is None or bool(low) == bool(inv.low_pulp_hp):
        return inv
    forced = dataclasses.replace(inv, low_pulp_hp=bool(low))
    if inv.hp_current is None:
        return forced
    return dataclasses.replace(forced, hp_current=min(int(inv.hp_current), int(forced.derived().hp_max or 0)))


def draft_limits(tx, cid, before, proposed):
    """Preview Finish against the proposed profile without saving it or changing the sheets."""
    previous = _campaign(cid, "", CampaignRules(**before))
    camp = _campaign(cid, "", CampaignRules(**proposed))

    def impact(inv, profile):
        limits = _creation_rules(inv, profile)
        return _with_hp(inv, _low_hp(limits)).derived().hp_max or "—", _talents(inv, limits)

    def change(old, new):
        return str(new) if old == new else f"{old} → {new}"

    rows = tx.execute("SELECT investigator_id FROM investigators WHERE creation_campaign_id=? AND status=? "
                      "ORDER BY investigator_id", (cid, STATUS_DRAFT))
    for (iid,) in rows:
        inv = repo.get(tx, iid)
        if inv.is_pulp:
            old_hp, old_count = impact(inv, previous)
            hp, count = impact(inv, camp)
            details = dict(hp=change(old_hp, hp), talents=change(old_count, count))
            if not camp.accepts(inv.ruleset):
                yield iid, inv.name, "cr_draft_limits_mismatch", details
            elif _creation_rules(inv, camp).talents is None:
                yield iid, inv.name, "cr_draft_personal", details
            else:
                yield iid, inv.name, "cr_draft_required", dict(details, n=count)
        elif camp.accepts(inv.ruleset):
            yield iid, inv.name, "cr_draft_standard", {}
        else:
            yield iid, inv.name, "cr_draft_mismatch", {}


def read_values(tx, character, keys, viewer, place, purpose):
    """Internal rule inputs, including implicit balances on incomplete drafts."""
    inv = repo.get(tx, character)
    if inv is None:
        raise NotFound(refusals.message("participant_missing"))
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    effective = hp_in_force(tx, inv)
    items = (Value(key, getattr(effective, key), getattr(inv, column), revision)
             for key, column in (("hp", "hp_current"), ("mp", "mp_current"), ("san", "san_current"), ("luck", "luck"))
             if keys is None or key in keys)
    return Values(revision, tuple(items))


def talents_bound(conn: sqlite3.Connection, inv) -> bool:
    """Whether a draft's talents number is its campaign's (creation_rules decides it), so the campaign's
    number binds it at Review and Finish (cocbot.pulp.rules.talent_problems, ``bound``)."""
    return inv.status == STATUS_DRAFT and creation_rules(conn, inv).talents is not None


def heroes_over_talents(conn: sqlite3.Connection, campaign_id: int, n: int) -> List[Tuple[str, int]]:
    """(name, creation talents held) of each finished Pulp hero playing in the campaign with more creation
    talents than ``n``, the number just set: the Keeper is told; the bot removes nothing."""
    rows = conn.execute(
        "SELECT i.name, COUNT(t.talent_key) FROM campaign_investigators ci JOIN investigators i "
        "ON i.investigator_id = ci.investigator_id JOIN investigator_talents t ON t.investigator_id = i.investigator_id "
        "AND t.kind = 'pulp' AND t.source = 'creation' WHERE ci.campaign_id = ? AND ci.status = 'active' "
        "AND i.status <> ? GROUP BY i.investigator_id HAVING COUNT(t.talent_key) > ? ORDER BY lower(i.name), i.investigator_id",
        (int(campaign_id), STATUS_DRAFT, int(n))).fetchall()
    return [(str(r[0]), int(r[1])) for r in rows]


__all__ = ["CreationCampaign", "CreationPlan", "CreationRules", "NO_CAMPAIGN", "NO_CAMPAIGN_OPTION",
           "campaign_for_creation", "channel_campaign", "choosable_campaigns", "creation_rules", "heroes_over_talents",
           "creation_talent_problems",
           "hp_in_force", "latest_rules", "low_hp_in_force", "plan_creation", "talents_bound", "talents_in_force"]
