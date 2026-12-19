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
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    found = None
    with get_conn(db_path) as conn:             # batch 14 S-2: a Sanity loss during a bout asks first
        here = CampaignService(conn).context(user, channel)
        if here is not None:
            from cocbot.campaigns.sanity_bouts import typed_loss_bout
            found = typed_loss_bout(conn, here.campaign.id, here.investigator.id, san)
    if found is not None:
        async def enter(it: discord.Interaction, said: Optional[str]) -> None:
            await _player_write(db_path, it, ctx, user, channel, raw, reason, said)
        await _ask_bout(db_path, interaction, ctx.lang, here.campaign.id, here.investigator.name, found, raw, enter,
                        public=True)
        return
    await _player_write(db_path, interaction, ctx, user, channel, raw, reason, None)


async def _player_write(db_path: str, interaction: discord.Interaction, ctx, user: object, channel: object, raw,
                        reason: Optional[str], said: Optional[str]) -> None:
    try:
        with get_conn(db_path) as conn:
            res = player_adjust(conn, user, channel, raw, reason)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    # lane Un-c: a change fully stopped at a bound writes nothing; the result is shown to the caller only
    await _post(db_path, interaction, res, ctx.lang, public=res.posted or bool(res.states), actor=user,
                said=said)      # a hit at 0, both rulesets


async def keeper_command(db_path: str, interaction: discord.Interaction, investigator: str, hp: Optional[str],
                         mp: Optional[str], san: Optional[str], luck: Optional[str], reason: Optional[str],
                         quiet: bool, campaign: Optional[str]) -> None:
    from apps.discord_bot.campaign_cog import resolve_campaign
    ctx = _ctx(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, channel, campaign, KEEPER_ROLES)
            iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
            from cocbot.campaigns.sanity_bouts import typed_loss_bout      # batch 14 S-2: asked before writing
            found = typed_loss_bout(conn, camp.id, iid, san)
            name = svc.entry(interaction.user.id, camp.id, iid).investigator.name if found is not None else ""
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    keeper = interaction.user.id
    if found is not None:
        async def enter(it: discord.Interaction, said: Optional[str]) -> None:
            await _keeper_write(db_path, it, ctx, keeper, channel, camp.id, iid, raw, reason, quiet, said)
        await _ask_bout(db_path, interaction, ctx.lang, camp.id, name, found, raw, enter, public=False)
        return
    await _keeper_write(db_path, interaction, ctx, keeper, channel, camp.id, iid, raw, reason, quiet, None)


async def _keeper_write(db_path: str, interaction: discord.Interaction, ctx, keeper: object, channel: object,
                        campaign_id: int, iid: int, raw, reason: Optional[str], quiet: bool,
                        said: Optional[str]) -> None:
    try:
        with get_conn(db_path) as conn:
            res = keeper_adjust(conn, keeper, campaign_id, iid, raw, reason, quiet)
            here = CampaignService(conn).campaign_for_channel(channel)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    public = (here is not None and here.id == res.campaign.id and not quiet
              and (res.posted or bool(res.states)))           # a hit at 0 that set a state, both rulesets
    await _post(db_path, interaction, res, ctx.lang, public=public, actor=keeper, said=said)


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def _ask_bout(db_path: str, interaction: discord.Interaction, lang: str, campaign_id: int, name: str, found,
                    raw, enter, public: bool) -> None:
    """Batch 14 S-2: the Sanity loss form's bout question (sanity_loss_views.BoutQuestionView), asked before the typed
    change is written; "The bout is over" writes it as typed (every field), "Still in the bout: no loss" writes none."""
    from apps.discord_bot.sanity_loss_views import TypedLoss, ask_typed_bout
    from cocbot.ui.keeper_text import resource_name
    typed = ", ".join(f"{resource_name(f, lang)} {str(v).strip()}" for f, v in raw.items() if (v or "").strip())
    await ask_typed_bout(interaction, TypedLoss(db_path, lang, name, enter), campaign_id, found, typed, public=public)


async def _post(db_path: str, interaction: discord.Interaction, res, lang: str, public: bool,
                actor: Optional[object] = None, said: Optional[str] = None) -> None:
    """The result. Lane S1: a public post that marks a hero dying carries that player's buttons. Lane S2: what a Sanity
    loss brings (the day's total, insanity, Roll INT on a public post). One change that does both carries both
    (pulp_next.join_views). Batch 14 S-2: after the bout question, said (the Keeper's answer) comes first and the post
    goes out as a follow-up; actor is who typed the change."""
    from apps.discord_bot.pulp_next import con_view, dying_view, join_views
    from apps.discord_bot.sanity_day_views import follow, send_parts, send_post, with_lines
    actor = interaction.user.id if actor is None else actor
    lines, view, news = follow(db_path, actor, res.campaign.id, res.investigator.id, res.san_event,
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
    if said is not None or interaction.response.is_done():
        text = text if said is None else f"{said}\n{text}"
        await send_parts(interaction.followup.send, interaction.followup.send, text, join_views(dying, con, view),
                         ephemeral=not public)
        return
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
