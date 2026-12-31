"""Campaign-aware `/check` resolution (no Discord).

In a channel linked to a campaign:

* the campaign's current rule profile decides critical/fumble bands;
* a participating player rolls with their investigator in the campaign (its own
  HP/MP/SAN/Luck, characteristics and skills; a Luck spend is logged in the campaign);
* anyone else (Keepers, non-members) rolls with their personal active
  investigator or a plain number, under the channel's campaign rules.

Outside campaign channels nothing changes: personal investigator, RAW rules,
public result. The standalone profile carries the rolling investigator's
ruleset (standard 7e when no investigator is involved).

A roll asked for with ``hidden`` (``/check hidden:True``) is private: only the roller sees it. A
campaign participant's is refused (the Keeper sees every roll in a campaign's channels; a player's private channel
with the Keeper is linked to the campaign instead), and the campaign's stored ``roll_visibility`` is no longer read.
``/roll hidden:True`` by the same people in the same channels is refused by the same decision (``_refuse_hidden``).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional, Tuple

from cocbot.campaigns.rules import STANDALONE_PROFILE, CampaignRules, standalone_profile
from cocbot.campaigns.membership import Campaign
from cocbot.campaigns.roster import CampaignContext
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTarget, resolve_check_target
from cocbot.characters.models import Investigator
from cocbot.characters.acting import personal
from cocbot.characters.sheet_values import damage_bonus_of
from engine.errors import InvalidState
from engine.text.i18n import Msg, render
from engine.rolling.expression import NamedTerm
from cocbot.rulesets import PULP, default_ruleset


@dataclass(frozen=True)
class CheckPlan:
    target: CheckTarget
    rules: CampaignRules = STANDALONE_PROFILE
    campaign: Optional[Campaign] = None
    rules_version: Optional[int] = None
    context: Optional[CampaignContext] = None       # set when rolling as a campaign participant
    hidden: bool = False                            # the roller asked that only they see the result
    concealed: bool = False                         # Keeper rolling for a participant, without access to their Luck

    @property
    def private(self) -> bool:
        return self.hidden          # the campaign's roll_visibility is no longer read

    @property
    def note(self) -> Optional[str]:
        """Footer text naming the campaign and rule profile used."""
        if self.campaign is None:
            return None
        return rules_note(self.campaign.name, self.rules_version, self.rules)


def rules_note(campaign_name: str, version: Optional[int], rules: CampaignRules, luck: bool = True,
               lang: str = "en") -> str:
    """``luck``: whether the roll this note is for can take Luck ("Luck spending on" is named only then). ``lang``:
    the viewer's language."""
    parts = [f"{campaign_name} · {render('b16p1_note_version', lang, v=version)}"]
    extras = [render("b16p1_note_pulp", lang)] if rules.ruleset == PULP else []
    if rules.critical_max > 1:
        extras.append(render("b16p1_note_critical", lang, n=f"{rules.critical_max:02d}"))
    if rules.fumble == "only_100":
        extras.append(render("b16p1_note_fumble100", lang))
    if rules.luck_spending and luck:
        extras.append(render("b16p1_note_luck_on", lang))
    if rules.luck_cap and luck:
        extras.append(render("b16p1_note_luck_cap", lang, n=rules.luck_cap))
    if rules.allow_other_ruleset:
        extras.append(render("b16p1_note_other", lang))
    if extras:
        parts.append(", ".join(extras))
    return " · ".join(parts)


_Scope = Tuple[Optional[Campaign], Optional[CampaignContext], Optional[Investigator], Optional[int],
               Optional[CampaignRules]]


def _scope(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
           channel_id: Optional[object], *, ambiguity="suggest") -> _Scope:
    """Who rolls /check here: (campaign, participant context, investigator, rules version, campaign rules).
    Outside an active campaign: the personal active investigator and no campaign rules."""
    svc = CampaignService(conn)
    camp = svc.campaign_for_channel(channel_id)
    if camp is None or camp.status != "active":
        return None, None, personal(conn, user_id, guild_id, ambiguity=ambiguity), None, None
    ctx = svc.context(user_id, channel_id)
    if ctx is not None:
        return camp, ctx, ctx.investigator, ctx.rules_version, ctx.rules
    version, rules = svc.channel_rules(camp.id)
    return camp, None, personal(conn, user_id, guild_id, ambiguity=ambiguity), version, rules


def check_ruleset(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
                  channel_id: Optional[object]) -> str:
    """The ruleset /check resolves skill names under here, for every reader of skill names on the
    /check path (the resolver and the autocomplete): the rolling investigator's; with none, the
    campaign's in an active campaign channel, otherwise the default ruleset."""
    camp, _, inv, _, rules = _scope(conn, user_id, guild_id, channel_id, ambiguity="suggest")
    if inv is not None:
        return inv.ruleset
    return rules.ruleset if camp is not None and rules is not None else default_ruleset()


def _refuse_hidden(camp: Optional[Campaign], ctx: Optional[CampaignContext], hidden: bool) -> None:
    """The one decision, for /check (plan_check) and /roll (refuse_hidden_roll): a hidden roll by a participant (a
    player with an active investigator in this channel's active campaign, _scope's context) is refused; the Keeper sees
    every roll in a campaign's channels (including /roll). Nothing is rolled."""
    if hidden and ctx is not None:
        raise InvalidState(Msg("kv_hidden_refused", campaign=camp.name))


def refuse_hidden_roll(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
                       channel_id: Optional[object]) -> None:
    """/roll hidden:true is refused exactly where /check hidden:true is (InvalidState); otherwise returns."""
    camp, ctx, _, _, _ = _scope(conn, user_id, guild_id, channel_id, ambiguity="suggest")
    _refuse_hidden(camp, ctx, True)


def roller_investigator(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
                        channel_id: Optional[object], *, ambiguity="refuse") -> Optional[Investigator]:
    """The investigator /check would roll with here (the campaign's for a participant), for /roll's `db`."""
    return _scope(conn, user_id, guild_id, channel_id, ambiguity=ambiguity)[2]


def dice_terms(inv: Investigator | None) -> dict[str, NamedTerm]:
    """Name every term even without a sheet, so syntax errors still come first."""
    bonus = damage_bonus_of(inv)
    if bonus is None:
        reason = Msg("rd_no_investigator") if inv is None else Msg("rd_no_str_siz", name=inv.name)
        return {"db": NamedTerm("rd_db", refusal=reason)}
    return {"db": NamedTerm("rd_db", bonus)}


def plan_check(conn: sqlite3.Connection, user_id: object, guild_id: Optional[object],
               channel_id: Optional[object], raw: str, hidden: bool = False, *, question_subject=None, pending=None) -> CheckPlan:
    if question_subject:
        # A wound or shock can be announced outside the campaign's linked channels.
        cid, iid = question_subject
        svc = CampaignService(conn)
        ctx = svc.participant_context(user_id, svc.campaign(cid))
        if ctx is None or ctx.investigator.id != iid:
            raise InvalidState(Msg("not_in_campaign"))
        camp, inv, version, rules = ctx.campaign, ctx.investigator, ctx.rules_version, ctx.rules
    else:
        camp, ctx, inv, version, rules = _scope(
            conn, user_id, guild_id, channel_id, ambiguity="suggest" if (raw or "").strip().isdigit() else "refuse")
    _refuse_hidden(camp, ctx, hidden)
    if camp is None or rules is None:
        target = resolve_check_target(conn, user_id, guild_id, raw, pending=pending, investigator=inv)
        roller = target.investigator
        return CheckPlan(target, standalone_profile(roller.ruleset) if roller is not None else STANDALONE_PROFILE,
                         hidden=hidden)
    target = resolve_check_target(conn, user_id, guild_id, raw, pending=pending, investigator=inv, ruleset=rules.ruleset)
    return CheckPlan(target, rules, camp, version, ctx, hidden)
