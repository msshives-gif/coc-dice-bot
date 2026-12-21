"""The campaign a draft is made for (docs/PULP.md "Making a character for a campaign").

One small screen, opened from the sheet editor's Campaign button (drafts) and from the Pulp options panel: a select
of the campaigns the player may make an investigator for here, plus "No campaign", saving on selection
(CampaignService.set_creation_campaign, with the revision the screen was drawn from), and a way back to where it
was opened. Also the lines other screens show about it: the step header line and the message after /character
create. Presentation only: what a campaign means for creation is decided in cocbot.campaigns.creation.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.posts import replies
from apps.discord_bot.posts.panels import Ctx, service, OwnedView
from cocbot.campaigns.creation import (CreationCampaign, choosable_campaigns, creation_rules,
                                       low_hp_in_force)
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import skill_cap_msg
from apps.discord_bot.posts.screen_tags import tag

NO_CAMPAIGN = "none"
OPTIONS_MAX = 25               # Discord select-menu limit: "No campaign" and 24 campaigns


def _rules_msg(ruleset: str) -> Msg:
    """A ruleset's name as a message: a parameter of another message is rendered in each language with it."""
    return Msg("pc_rules_pulp" if ruleset == PULP else "pc_rules_coc7e")


def header_line(conn, inv: Investigator, lang: str) -> Optional[str]:
    """The line every creation step carries: the campaign the draft is made for and the cap in force; None when
    it is made for no campaign."""
    cr = creation_rules(conn, inv)
    if cr.campaign is None:
        return None
    return render("ha_header", lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))


def created_campaign_line(ctx: Ctx, inv: Investigator, choices: int) -> Optional[str]:
    """After /character create: the campaign it is made for and the cap in force, and how to change it; when no
    campaign was chosen, that, and (with more than one to choose from) that there are several. Nothing when the
    player has no campaign to choose here and none was chosen."""
    with get_conn(ctx.db_path) as conn:
        cr = creation_rules(conn, inv)
    if cr.campaign is not None:
        text = render("ha_created_for", ctx.lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))
        with get_conn(ctx.db_path) as conn:
            # The campaign's low HP setting applies from creation.
            if low_hp_in_force(conn, inv):
                text += "\n" + render("cs_k_created_low_hp", ctx.lang, campaign=cr.campaign.name)
        return text
    if choices > 1:
        return render("ha_created_several", ctx.lang, n=choices)
    if choices == 1:
        return render("ha_created_none", ctx.lang)
    return None


def created_override_line(lang: str, inv: Investigator, asked: str, campaign: str, gone: bool) -> str:
    """After /character create: the ruleset option asked for was replaced by the campaign's, which the
    investigator uses, and how to get one of the asked ruleset (No campaign, or a campaign that takes it). When the
    campaign closed before the form came back the investigator keeps the ruleset decided at the command, and the
    line names the draft's control that changes it (Rules on the sheet editor; Switch in Pulp options)."""
    params = dict(campaign=campaign, rules=_rules_msg(inv.ruleset), asked=_rules_msg(asked))
    if gone:
        control = Msg("hr_control_switch" if inv.is_pulp else "hr_control_rules")
        return render("hr_created_override_gone", lang, control=control, **params)
    return render("hr_created_override", lang, **params)


def campaign_control_shown(conn, inv: Investigator, user_id: object, guild_id: Optional[object]) -> bool:
    """Whether a screen offers the Campaign control: on a draft made for a campaign, or for a player who
    has a campaign to choose here. Otherwise the screens are as they were before campaigns reached creation."""
    if inv.status != STATUS_DRAFT:
        return False
    return creation_rules(conn, inv).campaign is not None or bool(choosable_campaigns(conn, user_id, guild_id))


def shown_campaigns(listed: Sequence[CreationCampaign], current: Optional[int]) -> List[CreationCampaign]:
    """The campaigns the select holds (24 at most, beside "No campaign"): the first by name, and always the draft's
    own campaign when it is among those the player may choose."""
    shown = list(listed)[:OPTIONS_MAX - 1]
    if current is not None and current not in {c.id for c in shown}:
        mine = [c for c in listed if c.id == current]
        if mine:
            shown = shown[:OPTIONS_MAX - 2] + mine
    return shown


def render_campaign_choice(ctx: Ctx, investigator_id: int, origin: str = "editor"
                           ) -> Tuple[discord.Embed, "CampaignChoiceView"]:
    """The Campaign screen of a draft; ``origin`` ("editor" or "options"): where its Back button returns."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        listed = choosable_campaigns(svc.conn, ctx.owner_id, ctx.guild_id)
        cr = creation_rules(svc.conn, inv)
    lang = ctx.lang
    lines = [render("ha_campaign_intro", lang), ""]
    camp = cr.campaign
    if camp is None:
        lines.append(render("ha_campaign_current_none", lang))
    else:
        lines.append(render("ha_campaign_current", lang, campaign=camp.name, cap=skill_cap_msg(cr.cap or 0)))
        if camp.ruleset != inv.ruleset:
            lines.append(render("ha_campaign_ruleset_differs", lang, campaign=camp.name,
                                rules=_rules_msg(camp.ruleset), hero=_rules_msg(inv.ruleset)))
        if camp.id not in {c.id for c in listed}:
            lines.append(render("ha_campaign_unlisted", lang, campaign=camp.name))
    if not listed:
        lines.append(render("ha_campaign_none_here", lang))
    hidden = len(listed) - len(shown_campaigns(listed, camp.id if camp is not None else None))
    if hidden > 0:          # the select holds 24; say how many it leaves out
        lines.append(render("ha_campaign_more_hidden", lang, n=hidden))
    e = discord.Embed(title=render("ha_campaign_title", lang, name=inv.name)[:256], description="\n".join(lines)[:4096],
                      color=discord.Color.dark_gold())
    return e, tag(CampaignChoiceView(ctx, inv, listed, camp.id if camp is not None else None, origin), "campaign", inv.id)


class CampaignChoiceView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, listed: Sequence[CreationCampaign], current: Optional[int],
                 origin: str = "editor"):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.origin = inv, origin
        self.rev = inv.rev
        options = [discord.SelectOption(label=label("ha_no_campaign", lang, 100), value=NO_CAMPAIGN,
                                        default=current is None)]
        for c in shown_campaigns(listed, current):
            options.append(discord.SelectOption(
                label=c.name[:100], value=str(c.id), default=c.id == current,
                description=label("ha_campaign_option_desc", lang, 100, rules=_rules_msg(c.ruleset),
                                  cap=skill_cap_msg(c.skill_cap))))
        sel = discord.ui.Select(placeholder=label("ha_campaign_ph", lang, 150), options=options, row=0)
        sel.callback = self._on_pick  # type: ignore[assignment]
        self.campaign_select = sel
        self.add_item(sel)
        back = discord.ui.Button(label=label("btn_back", lang, 80), emoji="↩️", row=1,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.back_button = back
        self.add_item(back)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, self.campaign_select.values[0])

    async def choose(self, interaction: discord.Interaction, value: str) -> None:
        """Save the campaign picked (NO_CAMPAIGN: none) with this screen's revision, then draw the screen again."""
        lang = self.ctx.lang
        cid = None if value == NO_CAMPAIGN else int(value)
        try:
            with get_conn(self.ctx.db_path) as conn:
                inv = CampaignService(conn).set_creation_campaign(self.ctx.owner_id, self.inv.id, cid,
                                                                  guild_id=self.ctx.guild_id, expect_rev=self.rev)
                cr = creation_rules(conn, inv)
            embed, view = render_campaign_choice(self.ctx, self.inv.id, self.origin)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = (render("ha_campaign_saved", lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))
                   if cr.campaign is not None else render("ha_campaign_saved_none", lang))
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        if self.origin == "options":
            from apps.discord_bot.creation.pulp_creation_views import render_options
            try:
                embed, view = render_options(self.ctx, self.inv.id)
            except CharacterError:      # no Pulp options for this draft now (switched elsewhere): the editor
                await refresh_panel(interaction, self.ctx, self.inv.id)
                return
            await interaction.response.edit_message(content=None, embed=embed, view=view)
            return
        await refresh_panel(interaction, self.ctx, self.inv.id)

    def redraw(self) -> Tuple[discord.Embed, "CampaignChoiceView"]:
        return render_campaign_choice(self.ctx, self.inv.id, self.origin)


async def show_campaign_choice(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                               origin: str = "editor") -> None:
    try:
        embed, view = render_campaign_choice(ctx, investigator_id, origin)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


__all__: List[str] = ["CampaignChoiceView", "NO_CAMPAIGN", "created_campaign_line", "header_line",
                      "render_campaign_choice", "show_campaign_choice", "campaign_control_shown",
                      "created_override_line"]
