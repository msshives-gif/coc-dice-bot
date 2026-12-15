"""Campaign-aware `/check` resolution (no Discord).

In a channel linked to a campaign:

* the campaign's current rule profile decides critical/fumble bands and
  whether the roll is shown publicly or only to the roller;
* a participating player rolls with the *campaign view* of their investigator
  (campaign HP/MP/SAN/Luck, permanent characteristics and skills);
* anyone else (Keepers, non-members) rolls with their personal active
  investigator or a plain number, under the channel's campaign rules.

Outside campaign channels nothing changes: personal investigator, RAW rules,
public result. The standalone profile carries the rolling investigator's
ruleset (standard 7e when no investigator is involved).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional

from cocbot.campaigns.rules import STANDALONE_PROFILE, CampaignRules, standalone_profile
from cocbot.campaigns.service import Campaign, CampaignContext, CampaignService
from cocbot.characters.check_target import CheckTarget, resolve_check_target
from cocbot.rulesets import PULP


@dataclass(frozen=True)
class CheckPlan:
    target: CheckTarget
    rules: CampaignRules = STANDALONE_PROFILE
    campaign: Optional[Campaign] = None
    rules_version: Optional[int] = None
    context: Optional[CampaignContext] = None       # set when rolling as a campaign participant

    @property
    def private(self) -> bool:
        return self.campaign is not None and self.rules.roll_visibility == "private"

    @property
    def note(self) -> Optional[str]:
        """Footer text naming the campaign and rule profile used."""
        if self.campaign is None:
            return None
        return rules_note(self.campaign.name, self.rules_version, self.rules)


def rules_note(campaign_name: str, version: Optional[int], rules: CampaignRules) -> str:
    parts = [f"{campaign_name} · rules v{version}"]
    extras = ["Pulp Cthulhu"] if rules.ruleset == PULP else []
    if rules.critical_max > 1:
        extras.append(f"critical 01-{rules.critical_max:02d}")
    if rules.fumble == "only_100":
        extras.append("fumble 100 only")
    if rules.luck_spending:
        extras.append("Luck spending on")
    if rules.luck_cap:
        extras.append(f"Luck cap {rules.luck_cap}")
    if rules.allow_other_ruleset:
        extras.append("other rulesets allowed")
    if extras:
        parts.append(", ".join(extras))
    return " · ".join(parts)


def plan_check(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
               channel_id: Optional[object], raw: str) -> CheckPlan:
    svc = CampaignService(conn)
    camp = svc.campaign_for_channel(channel_id)
    if camp is None or camp.status != "active":
        target = resolve_check_target(conn, user_id, guild_id, raw)
        inv = target.investigator
        return CheckPlan(target, standalone_profile(inv.ruleset) if inv is not None else STANDALONE_PROFILE)
    ctx = svc.context(user_id, channel_id)
    if ctx is not None:
        target = resolve_check_target(conn, user_id, guild_id, raw, investigator=ctx.investigator)
        return CheckPlan(target, ctx.rules, ctx.campaign, ctx.rules_version, ctx)
    version, rules = svc.channel_rules(camp.id)
    return CheckPlan(resolve_check_target(conn, user_id, guild_id, raw), rules, camp, version)
