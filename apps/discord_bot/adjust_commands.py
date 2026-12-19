"""Lane Rs1: `/adjust` (a player's own campaign investigator) and `/keeper adjust` (the Keepers).

Both hand the change to the one writer, cocbot.campaigns.quick_adjust. A player's change is posted in the channel; a
Keeper's is posted in a channel linked to that campaign unless `quiet` is set, and shown only to the Keeper anywhere
else. Refusals are shown only to whoever ran the command. No confirmation step: the change is public, logged under
whoever made it, and the Keeper can revert it from the Keeper Console's History.
"""
from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands

from apps.discord_bot.views import reply_error
from cocbot.campaigns.quick_adjust import find_investigator, keeper_adjust, player_adjust
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.ui.quick_adjust_text import result_text

FIELD_DESC = "{name}: 7 sets it, +2 or -3 changes it, blank leaves it"
DESCRIBE = {"hp": FIELD_DESC.format(name="Hit points"), "mp": FIELD_DESC.format(name="Magic points"),
            "san": FIELD_DESC.format(name="Sanity"), "luck": FIELD_DESC.format(name="Luck"),
            "reason": "Why (kept in the campaign history, 200 characters at most)"}


def _ctx(db_path: str, interaction: discord.Interaction):
    from apps.discord_bot.campaign_cog import _ctx as campaign_ctx
    return campaign_ctx(db_path, interaction)


async def player_command(db_path: str, interaction: discord.Interaction, hp: Optional[str], mp: Optional[str],
                         san: Optional[str], luck: Optional[str], reason: Optional[str]) -> None:
    ctx = _ctx(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            res = player_adjust(conn, interaction.user.id, getattr(interaction, "channel_id", None),
                                {"hp": hp, "mp": mp, "san": san, "luck": luck}, reason)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await interaction.response.send_message(render("qa_nothing", ctx.lang), ephemeral=True)
        return
    # lane Un-c: a change fully stopped at a bound writes nothing; the result is shown to the caller only
    await _post(db_path, interaction, res, ctx.lang, public=res.posted or bool(res.states))     # a hit at 0, both rulesets


async def keeper_command(db_path: str, interaction: discord.Interaction, investigator: str, hp: Optional[str],
                         mp: Optional[str], san: Optional[str], luck: Optional[str], reason: Optional[str],
                         quiet: bool, campaign: Optional[str]) -> None:
    from apps.discord_bot.campaign_cog import resolve_campaign
    ctx = _ctx(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, channel, campaign, KEEPER_ROLES)
            iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
            res = keeper_adjust(conn, interaction.user.id, camp.id, iid,
                                {"hp": hp, "mp": mp, "san": san, "luck": luck}, reason, quiet)
            here = svc.campaign_for_channel(channel)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await interaction.response.send_message(render("qa_nothing", ctx.lang), ephemeral=True)
        return
    public = (here is not None and here.id == res.campaign.id and not quiet
              and (res.posted or bool(res.states)))           # a hit at 0 that set a state, both rulesets
    await _post(db_path, interaction, res, ctx.lang, public=public)


async def _post(db_path: str, interaction: discord.Interaction, res, lang: str, public: bool) -> None:
    """The result. Lane S1: a public post that marks a hero dying carries that player's buttons. Lane S2: what a Sanity
    loss brings (the day's total, insanity, Roll INT on a public post). One change that does both carries both
    (pulp_next.join_views)."""
    from apps.discord_bot.pulp_next import con_view, dying_view, join_views
    from apps.discord_bot.sanity_day_views import follow, send_post, with_lines
    lines, view, news = follow(db_path, interaction.user.id, res.campaign.id, res.investigator.id, res.san_event,
                               lang, public=public)
    dying = dying_view(db_path, res.states, lang, str(interaction.id)) if public else None
    con = con_view(db_path, res.campaign.id, res.investigator.id, res.hp_event_id, lang, str(interaction.id)) \
        if public else None                 # a big hit above 0: the player's Roll CON (as /pulp wound's)
    text = with_lines(result_text(res, lang, insanity_line=news is None), lines, res.reason)
    if any(c.field == "hp" and c.loss for c in res.changes):     # lane CB: armour on the sheet, said (not taken off)
        from apps.discord_bot.combat_views import armour_note
        with get_conn(db_path) as conn:
            note = armour_note(conn, res.investigator.id, res.investigator.name, lang)
        if note:
            text += "\n" + note
    await send_post(interaction, text, join_views(dying, con, view), ephemeral=not public)


async def investigator_choices(db_path: str, interaction: discord.Interaction,
                               current: str) -> List[app_commands.Choice[str]]:
    """The campaign's active participants by name (the value is the investigator's id), for its Keepers only."""
    from apps.discord_bot.campaign_cog import resolve_campaign
    ref = getattr(getattr(interaction, "namespace", None), "campaign", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), ref,
                                    KEEPER_ROLES)
            roster = svc.roster(interaction.user.id, camp.id)
    except CharacterError:
        return []
    cur = (current or "").strip().casefold()
    return [app_commands.Choice(name=e.investigator.name[:100], value=str(e.investigator.id))
            for e in roster if not cur or cur in e.investigator.name.casefold()][:25]


def register_adjust(bot) -> None:
    """The top-level `/adjust` (short to type), added by apps.discord_bot.main.register_commands."""
    @bot.tree.command(name="adjust", description="Change your campaign investigator's HP, MP, SAN or Luck (posted here)")
    @app_commands.describe(**DESCRIBE)
    async def adjust(interaction: discord.Interaction, hp: Optional[str] = None, mp: Optional[str] = None,
                     san: Optional[str] = None, luck: Optional[str] = None, reason: Optional[str] = None) -> None:
        await player_command(bot.db_path, interaction, hp, mp, san, luck, reason)


__all__ = ["DESCRIBE", "investigator_choices", "keeper_command", "player_command", "register_adjust"]
