"""Find the investigator a table roll concerns and check who can act on the result."""
from __future__ import annotations

from typing import List, Optional, Tuple

import discord

from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.collection import playing_campaign, suggestion_name, suggestions
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg
from cocbot.pulp.amnesia import applies
from cocbot.pulp.service import PulpService
from engine.table import audience
from engine.text import limits


from cocbot.pulp.table_changes import Target, require_insane_offer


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
        if here is not None and here.status == "active" and audience.is_gm(svc.conn, here.id, user):
            if not (text or "").strip():
                return None
            if " (#" in text:
                text = _read([e.investigator for e in svc.roster(user, here.id)], text)
            iid = find_investigator(svc, user, here.id, text)
            return Target(svc.entry(user, here.id, iid).investigator, here.id)
        try:
            hero = PulpService(conn).acting_hero(user, interaction.guild_id, channel)
        except CharacterError:
            if (text or "").strip():
                raise
            return None
    if text and " (#" in text:
        text = _read([hero.inv], text)
    if (text or "").strip() and not _is_named(hero.inv, text):
        raise InvalidState(Msg("nt_only_own"))
    return Target(hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None)


def target_choices(db_path: str, interaction: discord.Interaction, current: str) -> List[Tuple[str, str]]:
    """(name, value) for the `investigator:` autocomplete: this channel's participants for its Keepers (the list
    `/keeper adjust` gives), the caller's own investigator here for anyone else."""
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(channel)
            if here is not None and audience.is_gm(svc.conn, here.id, user):
                invs = [e.investigator for e in svc.roster(user, here.id)]
            else:
                invs = [PulpService(conn).acting_hero(user, interaction.guild_id, channel).inv]
    except CharacterError:
        return []
    by_id = {c.value: c.name for c in _labels(invs, current)}
    return [(by_id[str(i.id)], str(i.id)) for i in suggestions(invs, current, fold=str.casefold)[:limits.OPTIONS]]


def _labels(invs, current, read=None):
    from apps.discord_bot.posts.option_labels import labels, numbered
    return labels([(str(i.id), i.name, numbered(i.name, i.id) if suggestion_name(i, current) != i.name else i.name)
                   for i in invs], read=read, number_search=True)


def _read(invs, text):
    return _labels(invs, text.strip().rsplit(" (#", 1)[-1].rstrip(")"), text)


def is_playing_in_campaign(db_path: str, investigator_id: int) -> bool:
    with get_conn(db_path) as conn:
        return playing_campaign(conn, investigator_id) is not None


def channel_linked(db_path: str, campaign_id: int, channel_id: object) -> bool:
    """The channel is still one of the campaign's (as the Sanity-loss button decides it)."""
    with get_conn(db_path) as conn:
        here = CampaignService(conn).campaign_for_channel(channel_id)
    return here is not None and here.id == campaign_id

