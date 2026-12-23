"""The /campaign commands for creating, inspecting, joining and leaving campaigns."""
from __future__ import annotations

from typing import Optional, Tuple

import discord
from discord import app_commands

from apps.discord_bot.campaigns.campaign_confirmations import confirm_leave, press
from apps.discord_bot.campaigns.campaign_context import CAMPAIGN_DESC, CampaignCogBase, resolve_campaign
from engine.discord import announcer, replies
from engine.discord.channels import gm_mention
from apps.discord_bot.campaigns.rejoin import announce_join
from cocbot.campaigns.membership import ROLE_KEEPER, Campaign, ROLE_ASSISTANT, ROLE_PLAYER
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.errors import CharacterError, NotFound, InvalidState
from engine.storage.connection import get_conn
from cocbot.db.repo_investigators import get as repo_get
from engine.text.i18n import Msg, render
from cocbot.ui.keeper_text import role_name, rules_summary
from engine.table.console_text import mention
from engine.text.variant_text import notes_text, variant_name


def join_action(conn, user_id: object, campaign_id: int, investigator_id: int, lang: str) -> Tuple[str, str, tuple]:
    """What `/campaign join` does with one investigator (also the Join button at Finish): joins or
    sends the request, as the campaign is set up; returns the reply and the public line for the campaign's channel
    naming the Keeper. The service's refusals are raised."""
    svc = CampaignService(conn)
    inv = InvestigatorService(conn).get(user_id, investigator_id)
    before = svc._member(campaign_id, user_id)          # a request this one replaces
    status = svc.join(user_id, campaign_id, inv.id)
    replaced = None
    if (status == "requested" and before is not None and before.status == "requested"
            and before.pending_investigator_id and int(before.pending_investigator_id) != inv.id):
        old = repo_get(conn, int(before.pending_investigator_id))
        replaced = old.name if old is not None else "?"
    camp = svc._campaign(campaign_id)
    notes = svc.join_warnings(campaign_id, inv)          # never a block
    code = "camp_joined" if status == "active" else "camp_requested"
    text = render(code, lang, name=inv.name, campaign=camp.name)
    if replaced is not None:
        text += "\n" + render("cs_k_request_replaces", lang, old=replaced, name=inv.name)
    if notes:
        text += "\n" + notes_text(notes, lang)
    post = render("un_post_joined" if status == "active" else "un_post_requested", lang, name=inv.name,
                  user=mention(user_id), campaign=camp.name, keeper=gm_mention(conn, campaign_id))
    if replaced is not None:
        post += " " + render("cs_k_post_request_replaces", lang, old=replaced)
    package = [n for n in notes if getattr(n, "code", None) in ("xp_join_note", "sw_p_join_san_zero", "fx18z_blaze",
                                                                "cs_k_join_low_hp", "b14m_join_note", "b16i_join_note")]   # join notes, marks included: the table hears them too
    if package:
        post += "\n" + notes_text(package, lang)
    return text, post, svc.last_rejoin


def campaign_to_leave(svc: CampaignService, user_id: object, channel_id: Optional[object], ref: Optional[str]) -> Campaign:
    """The campaign `/campaign leave` would leave, refused in a player's words before any
    confirmation: the campaign named, else this channel's (when the user is a member of it), else the only one the
    user is in. The service's own refusals (an ended campaign, the primary Keeper) are asked first too."""
    roles = (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER)
    if ref:
        camp = resolve_campaign(svc, user_id, channel_id, ref, roles)
    else:
        here = svc.campaign_for_channel(channel_id)
        mine = svc.list_for(user_id, roles)
        if here is not None and svc.role_of(here.id, user_id) in roles:
            camp = here
        elif here is not None:
            raise NotFound(Msg("cs_k_leave_not_member", campaign=here.name))
        elif len(mine) == 1:
            camp = mine[0][0]
        elif not mine:
            raise NotFound(Msg("cs_k_leave_none"))
        else:
            raise NotFound(Msg("cs_k_leave_choose"))
    _, member = svc._require(camp.id, user_id, roles)
    if member.role == ROLE_KEEPER:
        raise InvalidState(Msg("primary_cannot_leave"))
    return camp


# /campaign create's ruleset (the same two as /keeper rules ruleset:, see keeper/rule_options.py)
_CREATE_RULESETS = [app_commands.Choice(name="Standard Call of Cthulhu 7e", value="coc7e"),
                    app_commands.Choice(name="Pulp Cthulhu", value="pulp")]


class CampaignCog(CampaignCogBase, group_name="campaign", group_description="Campaigns: create, join, leave"):
    @announcer.command(name="create", description="Create a campaign; you become its Keeper")
    @app_commands.describe(name="Campaign name", link_channel="Link this channel to the campaign (default: yes)",
                           ruleset="Standard 7e or Pulp Cthulhu (default: the bot's default; /keeper rules changes it)")
    @app_commands.choices(ruleset=_CREATE_RULESETS)
    async def create(self, interaction: discord.Interaction, name: str, link_channel: bool = True,
                     ruleset: Optional[app_commands.Choice[str]] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                from cocbot.campaigns.lifecycle import _name_taken
                clean = " ".join(str(name or "").split())
                if interaction.guild_id and clean and _name_taken(conn, 0, clean, interaction.guild_id):
                    # the rule /keeper rename follows (another active campaign of this server)
                    raise InvalidState(Msg("fx13k_name_taken", name=clean))
                camp = svc.create(
                    interaction.user.id, name,
                    channel_id=ctx.channel_id if link_channel and interaction.guild_id else None,
                    guild_id=interaction.guild_id)
                if ruleset is not None:             # as /keeper rules ruleset: would set it (Pulp: Luck on)
                    svc.set_rules(interaction.user.id, camp.id, ruleset=ruleset.value)
                rules = svc.channel_rules(camp.id)[1]
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        linked = render("camp_created_channel", ctx.lang) if link_channel and interaction.guild_id else ""
        text = render("camp_created", ctx.lang, name=camp.name, id=camp.id, channel=linked)
        text += "\n" + render("sw_k_created_ruleset", ctx.lang,
                              ruleset={c: variant_name(rules.ruleset, c) for c in ("en", "zh")})
        await replies.private(interaction, text)

    @announcer.command(name="info", description="Show this channel's campaign, its Keeper and its rules")
    async def info(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        with get_conn(self.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(ctx.channel_id)
            if camp is None:
                await replies.private(interaction, render("camp_info_none", ctx.lang))
                return
            version, rules = svc.channel_rules(camp.id)
            keeper = conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND role='keeper' "
                                  "AND status='active'", (camp.id,)).fetchone()
            role = svc.role_of(camp.id, interaction.user.id)
            cctx = svc.context(interaction.user.id, ctx.channel_id)
            channels = [f"<#{c}>" for c in svc.linked_channels(camp.id)]
        body = render("camp_info_body", ctx.lang, keeper=mention(keeper[0]) if keeper else "—",
                      role={c: role_name(role, c) for c in ("en", "zh")} if role else "—", version=version,
                      rules={c: rules_summary(rules, c) for c in ("en", "zh")})   # each language once
        ruleset = {c: variant_name(rules.ruleset, c) for c in ("en", "zh")}
        body += "\n" + render("pp_camp_ruleset", ctx.lang, ruleset=ruleset)
        if rules.allow_other_ruleset:
            body += "\n" + render("pp_camp_other_allowed", ctx.lang, ruleset=ruleset)
        body += "\n" + render("camp_info_channels", ctx.lang,
                              channels={"en": ", ".join(channels), "zh": "、".join(channels)})
        if cctx is not None:
            body += "\n" + render("camp_info_playing", ctx.lang, name=cctx.investigator.name)
        embed = discord.Embed(title=render("camp_info_title", ctx.lang, name=camp.name)[:256], description=body,
                              color=discord.Color.dark_purple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @announcer.command(name="join", description="Join a campaign with one of your ready investigators")
    @app_commands.describe(investigator="Your investigator (name or #id)", campaign=CAMPAIGN_DESC)
    async def join(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                if campaign:
                    if not campaign.strip().isdigit():
                        raise NotFound(Msg("campaign_not_found"))
                    cid = int(campaign)
                else:
                    here = svc.campaign_for_channel(ctx.channel_id)
                    if here is None:
                        raise NotFound(Msg("camp_info_none"))
                    cid = here.id
                inv = InvestigatorService(conn).find(interaction.user.id, investigator)
            text, post, offers = press(ctx, interaction, cid, "join",
                               lambda tx: join_action(tx, interaction.user.id, cid, inv.id, ctx.lang), hero=inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await replies.private(interaction, text)
        await announce_join(interaction, ctx, cid, post, offers)

    @join.autocomplete("investigator")
    async def _join_investigator(self, interaction: discord.Interaction, current: str):
        with get_conn(self.db_path) as conn:
            invs = InvestigatorService(conn).list(interaction.user.id)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{i.name} (#{i.id})"[:100], value=str(i.id))
                for i in invs if i.status == "ready" and (not cur or cur in i.name.lower())][:25]

    @announcer.command(name="leave", description="Leave a campaign (your investigator keeps its values)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def leave(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                camp = campaign_to_leave(CampaignService(conn), interaction.user.id, ctx.channel_id, campaign)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return

        await confirm_leave(interaction, ctx, camp)

    leave.autocomplete("campaign")(CampaignCogBase.any_campaigns)
