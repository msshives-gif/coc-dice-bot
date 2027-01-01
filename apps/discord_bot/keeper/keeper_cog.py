"""The /keeper commands for running a campaign and opening the Keeper Console."""

from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands

from apps.discord_bot.campaigns.campaign_context import CAMPAIGN_DESC, resolve_campaign
from engine.discord import campaign_commands
from engine.discord.campaign_commands import CampaignCogBase
from apps.discord_bot.keeper.adjust_commands import DESCRIBE as ADJUST_DESCRIBE, investigator_choices, keeper_command
from apps.discord_bot.keeper.change_options import closest_change_name, change_choices
from apps.discord_bot.keeper.keeper_views import change_ruling
from apps.discord_bot.keeper.roster_views import render_roster
from engine.discord import announcer, sheet_receipts, replies
from engine.discord.channels import LinkTarget, at_channel
from cocbot.campaigns.keeper_sheet import keeper_change
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, NotFound
from engine.storage.connection import get_conn
from engine.text.i18n import localize, render
from cocbot.pulp.low_hp import keeper_set_low_hp
from cocbot.rulesets import default_ruleset
from apps.discord_bot.play.sanity.game_day_views import day_command
from apps.discord_bot.play.luck.pulp_views import keeper_luck_recovery
from apps.discord_bot.play.rolls.improvement_views import keeper_development
from apps.discord_bot.play.wounds.rest_recovery_views import rest_command, recovery_command
from apps.discord_bot.keeper.sheet_and_check import sheet_command, check_command
from apps.discord_bot.keeper.party_views import party_command
from apps.discord_bot.sheet.sheet_pdf_command import keeper_pdf
from apps.discord_bot.play.rolls.check_subjects import subject_choices, subject_value
from apps.discord_bot.posts.option_labels import guard_labels, value_for


CHECK_DIFFICULTIES = [app_commands.Choice(name="Regular", value="regular"),      # as /check's
                      app_commands.Choice(name="Hard", value="hard"),
                      app_commands.Choice(name="Extreme", value="extreme")]


class KeeperCog(CampaignCogBase, group_name="keeper", group_description="Keeper Console for campaigns you run"):
    async def _campaign(self, it, text, *, primary=False):
        if text and " (#" in text:
            choices = self.primary_campaigns if primary else self.gm_campaigns
            return value_for(text, await choices(it, text))
        return text

    async def _participant(self, it, campaign, text):
        if " #" in text or " (#" in text:
            from apps.discord_bot.keeper.adjust_commands import investigator_value
            return await investigator_value(self.db_path, it, campaign, text)
        return text

    @announcer.command(name="panel", description="Open the private Keeper Console for campaign Rules and roster management")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def panel(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        ctx = self.ctx(interaction)
        try:
            camp = self.resolve(interaction, campaign)
            embed, view = render_roster(ctx, camp.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @announcer.command(name="invite", description="Invite a player (or approve their pending request)")
    @app_commands.describe(user="Player to invite", campaign=CAMPAIGN_DESC)
    async def invite(self, interaction: discord.Interaction, user: discord.User,
                     campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        await campaign_commands.invite(self, interaction, user, campaign)

    @announcer.command(name="remove", description="Remove a player from a campaign")
    @app_commands.describe(user="Player to remove", reason="Reason (kept in the campaign history)",
                           campaign=CAMPAIGN_DESC)
    async def remove(self, interaction: discord.Interaction, user: discord.User, reason: Optional[str] = None,
                     campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        await campaign_commands.remove(self, interaction, user, reason, campaign)

    @announcer.command(name="assistant", description="Grant or revoke assistant Keeper (primary Keeper only)")
    @app_commands.describe(user="User", enabled="True to grant, False to revoke", campaign=CAMPAIGN_DESC)
    async def assistant(self, interaction: discord.Interaction, user: discord.User, enabled: bool,
                        campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign, primary=True)
        await campaign_commands.assistant(self, interaction, user, enabled, campaign)

    @announcer.command(name="channel", description="Link or unlink this channel (primary Keeper only)")
    @app_commands.describe(link="True to link this channel, False to unlink it", campaign=CAMPAIGN_DESC,
                           target="Channel, forum or thread in this server (defaults to here)")
    async def channel(self, interaction: discord.Interaction, link: bool, campaign: Optional[str] = None,
                      target: Optional[app_commands.Transform[object, LinkTarget]] = None) -> None:
        campaign = await self._campaign(interaction, campaign, primary=True)
        await campaign_commands.channel(self, interaction, link, campaign, target)

    @announcer.command(name="luck_recovery", description="Roll Luck recovery for every investigator (Pulp: session start; 7e: after a session)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def luck_recovery(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        ctx = self.ctx(interaction)
        try:
            camp = self.resolve(interaction, campaign)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await keeper_luck_recovery(interaction, ctx, camp)

    @announcer.command(name="development", description="Open the development phase: each player rolls their ticked skills")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def development(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        ctx = self.ctx(interaction)
        try:
            camp = self.resolve(interaction, campaign)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await keeper_development(interaction, ctx, camp)

    @announcer.command(name="day", description="Begin a new game day: Sanity lost today starts again (posted here)")
    async def day(self, interaction: discord.Interaction) -> None:
        await day_command(self.db_path, interaction)

    @announcer.command(name="rest", description="Give the latest game day's rest (natural healing), as the button on /keeper day's post")
    async def rest(self, interaction: discord.Interaction) -> None:
        await rest_command(self.db_path, interaction)

    @announcer.command(name="recovery", description="Standard 7e: post the week's recovery rolls for Major Wounds (posted here)")
    async def recovery(self, interaction: discord.Interaction) -> None:
        await recovery_command(self.db_path, interaction)

    # the body is apps.discord_bot.keeper.adjust_commands (the one writer: cocbot.campaigns.quick_adjust)
    @announcer.command(name="adjust", description="Change an investigator's HP, MP, SAN or Luck (posted in its channel)")
    @app_commands.describe(investigator="Investigator in the campaign", quiet=render("sfb_quiet", "en"),
                           campaign=CAMPAIGN_DESC, **ADJUST_DESCRIBE)
    @guard_labels
    async def adjust(self, interaction: discord.Interaction, investigator: str, hp: Optional[str] = None,
                     mp: Optional[str] = None, san: Optional[str] = None, luck: Optional[str] = None,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        await keeper_command(self.db_path, interaction, investigator, hp, mp, san, luck, reason, quiet, campaign)

    @adjust.autocomplete("investigator")
    @at_channel(1)
    async def _adjust_investigators(self, interaction: discord.Interaction, current: str):
        return await investigator_choices(self.db_path, interaction, current)

    # the bodies are apps.discord_bot.keeper.sheet_and_check
    @announcer.command(name="low_hp", description="Pulp: apply or remove low-pulp hit points for one finished hero (posted here)")
    @app_commands.describe(investigator="Investigator in the campaign",
                           on="Yes: (CON+SIZ)/10 hit points (Pulp Cthulhu p. 42); no: the usual (CON+SIZ)/5",
                           campaign=CAMPAIGN_DESC)
    @guard_labels
    async def low_hp(self, interaction: discord.Interaction, investigator: str, on: bool,
                     campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        ctx = self.ctx(interaction)
        channel = getattr(interaction, "channel_id", None)
        try:
            camp = self.resolve(interaction, campaign, KEEPER_ROLES)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
                res = keeper_set_low_hp(conn, interaction.user.id, camp.id, iid, on)
                here = svc.campaign_for_channel(channel)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if not here or here.id != camp.id or not sheet_receipts.Receipt().ids:
            await replies.private(interaction, render("kp_applied", ctx.lang))
        if res.clamped is not None:
            await announcer.post(interaction, render("fx13p_low_hp_clamped", ctx.lang, kept=res.clamped, hp=res.hp_after))

    @announcer.command(name="sheet", description="See a participant's whole sheet (only you see it)")
    @app_commands.describe(investigator="Investigator in the campaign", campaign=CAMPAIGN_DESC)
    @guard_labels
    async def sheet(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        await sheet_command(self.db_path, interaction, investigator, campaign)

    @announcer.command(name="check", description="Roll a check for a participant that only you see")
    @app_commands.describe(investigator="Investigator in the campaign", subject=render("keeper_check_skill", "en"),
                           difficulty="Required difficulty (default Regular)", bonus="Bonus dice",
                           penalty="Penalty dice", campaign=CAMPAIGN_DESC)
    @app_commands.choices(difficulty=CHECK_DIFFICULTIES)
    @guard_labels
    async def check(self, interaction: discord.Interaction, investigator: str, subject: str,
                    difficulty: Optional[app_commands.Choice[str]] = None,
                    bonus: app_commands.Range[int, 0] = 0,
                    penalty: app_commands.Range[int, 0] = 0,
                    campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        await check_command(self.db_path, interaction, investigator, subject,
                            difficulty.value if difficulty else "regular", bonus, penalty, campaign)

    # the party readout (party_views) and its roll prompts (party_prompts)
    @announcer.command(name="party", description="The party's numbers for one skill or characteristic, high to low (private), with roll prompts")
    @app_commands.describe(what=render("keeper_party_skill", "en"))
    async def party(self, interaction: discord.Interaction, what: str) -> None:
        if " / " in what or what.strip().endswith("]") or len(what.strip()) == 100:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                here = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
                rules = svc.channel_rules(here.id)[1] if here else None
                what = subject_value(conn, replies.language(conn, interaction), what, None,
                                     rules.ruleset if rules else default_ruleset(),
                                     modern_game=rules.modern_game if rules else False)
        await party_command(self.bot, self.db_path, interaction, what)

    @at_channel(1)
    async def _party_what(self, interaction: discord.Interaction, current: str):
        """/check's own list of subjects, with no investigator's values (the campaign's ruleset here)."""
        with get_conn(self.db_path) as conn:
            lang = replies.language(conn, interaction)
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            rules = svc.channel_rules(here.id)[1] if here is not None else None
            return subject_choices(conn, lang, current or "", None, rules.ruleset if rules else default_ruleset(),
                                   stat_names=True, modern_game=rules.modern_game if rules else False)

    @announcer.command(name="pdf", description="Get a participant's sheet as a filled PDF (only you see it)")
    @app_commands.describe(investigator="Investigator in the campaign", campaign=CAMPAIGN_DESC)
    @guard_labels
    async def pdf(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        await keeper_pdf(self.db_path, interaction, investigator, campaign)

    # one skill or characteristic of a participant (cocbot.campaigns.keeper_sheet)
    @announcer.command(name="change", description=render("fx18z_cmd", "en"))
    @app_commands.describe(investigator="Investigator in the campaign", what=render("fx18z_what", "en"),
                           value=render("fx18z_value", "en"), reason="Why (kept in the campaign history)",
                           quiet=render("sfb_quiet", "en"), campaign=CAMPAIGN_DESC)
    @guard_labels
    async def change(self, interaction: discord.Interaction, investigator: str, what: str, value: str,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign)
        investigator = await self._participant(interaction, campaign, investigator)
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                camp = resolve_campaign(svc, interaction.user.id, ctx.channel_id, campaign, KEEPER_ROLES)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
                choices = change_choices(self.db_path, interaction, "", read=(camp.id, iid))
                what = value_for(what, choices)
                res = keeper_change(conn, interaction.user.id, camp.id, iid, what, value, reason, quiet=quiet)
                text = change_ruling(conn, res, ctx.lang)
                here = svc.campaign_for_channel(ctx.channel_id)
        except NotFound as e:
            closest = closest_change_name(self.db_path, e, ctx.lang)
            if closest is None:
                await replies.reply_error(interaction, e, ctx.db_path)
            else:
                await replies.private(interaction, replies.error_text(e, ctx.lang, ctx.db_path) + "\n" + closest)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        pools = "\n".join(localize(m, ctx.lang) for m in res.private_pools)
        away = not here or here.id != camp.id
        if quiet and pools:
            text = "\n".join(filter(None, (text, pools)))
        elif not quiet and away:
            await replies.private(interaction, "\n".join(filter(None, (render("kp_applied", ctx.lang), pools))))
        receipt = sheet_receipts.Receipt(interaction)
        if quiet or text:
            await announcer.post(interaction, text, receipt=receipt)
        if pools and not quiet and not away:
            await replies.private(interaction, pools)
        elif not receipt.text and not interaction.response.is_done():
            await replies.private(interaction, render("kp_applied", ctx.lang))

    @at_channel(1)
    async def _change_what(self, interaction: discord.Interaction, current: str):
        """`/keeper change`'s what: the participant's characteristics and skills (as /check
        offers them), then the other skills of its ruleset."""
        return change_choices(self.db_path, interaction, current)

    # rename and end (archive) a campaign, primary Keeper only (cocbot.campaigns.lifecycle)
    @announcer.command(name="rename", description="Rename a campaign (primary Keeper only; posted in its channel)")
    @app_commands.describe(name="The new name", campaign=CAMPAIGN_DESC)
    async def rename(self, interaction: discord.Interaction, name: str, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign, primary=True)
        await campaign_commands.rename(self, interaction, name, campaign)

    @announcer.command(name="end", description="End (archive) a campaign: its investigators are released (asks first)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def end(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        campaign = await self._campaign(interaction, campaign, primary=True)
        await campaign_commands.end(self, interaction, campaign)

    sheet.autocomplete("investigator")(_adjust_investigators)
    low_hp.autocomplete("investigator")(_adjust_investigators)
    check.autocomplete("investigator")(_adjust_investigators)
    pdf.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("what")(_change_what)
    party.autocomplete("what")(_party_what)

    for _cmd in (panel, invite, remove, luck_recovery, development, adjust, sheet, check, pdf, change, low_hp):
        _cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for _cmd in (assistant, channel, rename, end):
        _cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del _cmd


__all__: List[str] = ["KeeperCog"]
