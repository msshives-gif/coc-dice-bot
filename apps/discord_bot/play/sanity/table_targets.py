"""Find the investigator a table roll concerns and check who can act on the result."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import discord

from cocbot import event_kinds as ek
from cocbot.campaigns import standing
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.collection import playing_campaign
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg
from cocbot.pulp.amnesia import applies
from cocbot.pulp.service import PulpService
from cocbot.rulesets import PULP


@dataclass(frozen=True)
class Target:
    """The investigator a table result is about, and the campaign it plays in here (None: none)."""
    inv: Investigator
    campaign_id: Optional[int]
    insanity_event: Optional[int] = None
    repeat_loss: Optional[int] = None

    @property
    def name(self) -> str:
        return self.inv.name


def require_insane_offer(conn, campaign_id, iid, channel_id, event_id) -> None:
    """Both the Keeper's roll and the player's Add must still belong to this hero and campaign."""
    standing.require(conn, campaign_id, iid)
    svc = CampaignService(conn)
    here = svc.campaign_for_channel(channel_id)
    if (here is None or here.id != campaign_id or svc.channel_rules(campaign_id)[1].ruleset != PULP
            or not svc._view(svc._participant(campaign_id, iid)).is_pulp):
        raise InvalidState(Msg("fx17c_talent_rules"))
    if event_id is not None and not conn.execute(
            "SELECT 1 FROM campaign_conditions c JOIN campaign_events e ON e.old_value=CAST(c.condition_id AS TEXT) "
            f"WHERE e.event_id=? AND e.kind='{ek.SANITY_INSANITY}' AND c.campaign_id=? AND c.investigator_id=? "
            "AND c.removed_at IS NULL", (event_id, campaign_id, iid)).fetchone():
        raise InvalidState(Msg("fx17c_talent_gone"))


def amnesia_applies(db_path: str, target: Target) -> bool:
    """A bout's Amnesia sets the bot's own condition (its own buttons) for this target."""
    with get_conn(db_path) as conn:
        return applies(conn, target.campaign_id, target.inv)


def no_pulp_talents(db_path: str, target: Optional[Target]) -> bool:
    """Whether a bout's Amnesia is worded for an investigator with no pulp talents to lose (a standard 7e
    investigator anywhere, or anyone in a standard 7e campaign); False with no target (nobody named)."""
    if target is None:
        return False
    if target.campaign_id is None:
        return not getattr(target.inv, "is_pulp", False)
    return not amnesia_applies(db_path, target)


def _is_named(inv: Investigator, text: str) -> bool:
    value = " ".join(str(text or "").split())
    return value == str(inv.id) or value.casefold() == inv.name.casefold()


def resolve_target(db_path: str, interaction: discord.Interaction, text: Optional[str]) -> Optional[Target]:
    """Who a /pulp table roll is about. A Keeper or assistant of this channel's active campaign: the participant
    `text` names (as `/keeper adjust` finds it), else nobody. Anyone else: their own investigator here, as the Pulp
    actions resolve it; naming another is refused. Raises the refusals."""
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        here = svc.campaign_for_channel(channel)
        if here is not None and here.status == "active" and svc.role_of(here.id, user) in KEEPER_ROLES:
            if not (text or "").strip():
                return None
            iid = find_investigator(svc, user, here.id, text)
            return Target(svc.entry(user, here.id, iid).investigator, here.id)
        try:
            hero = PulpService(conn).acting_hero(user, interaction.guild_id, channel)
        except CharacterError:
            if (text or "").strip():
                raise
            return None
    if (text or "").strip() and not _is_named(hero.inv, text):
        raise InvalidState(Msg("nt_only_own"))
    return Target(hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None)


def target_choices(db_path: str, interaction: discord.Interaction, current: str) -> List[Tuple[str, str]]:
    """(name, value) for the `investigator:` autocomplete: this channel's participants for its Keepers (the list
    `/keeper adjust` gives), the caller's own investigator here for anyone else."""
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    cur = (current or "").strip().casefold()
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(channel)
            if here is not None and svc.role_of(here.id, user) in KEEPER_ROLES:
                invs = [e.investigator for e in svc.roster(user, here.id)]
            else:
                invs = [PulpService(conn).acting_hero(user, interaction.guild_id, channel).inv]
    except CharacterError:
        return []
    return [(i.name[:100], str(i.id)) for i in invs if not cur or cur in i.name.casefold()][:25]


def is_playing_in_campaign(db_path: str, investigator_id: int) -> bool:
    with get_conn(db_path) as conn:
        return playing_campaign(conn, investigator_id) is not None


def channel_linked(db_path: str, campaign_id: int, channel_id: object) -> bool:
    """The channel is still one of the campaign's (as the Sanity-loss button decides it)."""
    with get_conn(db_path) as conn:
        here = CampaignService(conn).campaign_for_channel(channel_id)
    return here is not None and here.id == campaign_id


def is_keeper(db_path: str, campaign_id: int, user_id: object) -> bool:
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(campaign_id, user_id) in KEEPER_ROLES
