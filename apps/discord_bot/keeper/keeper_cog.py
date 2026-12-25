"""The /keeper commands for running a campaign and opening the Keeper Console."""
from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands

from apps.discord_bot.campaigns.campaign_confirmations import confirm_end, confirm_remove, press
from apps.discord_bot.campaigns.campaign_context import CAMPAIGN_DESC, CampaignCogBase, resolve_campaign
from apps.discord_bot.keeper.adjust_commands import DESCRIBE as ADJUST_DESCRIBE, investigator_choices, keeper_command
from apps.discord_bot.keeper.change_options import closest_change_name, change_choices
from apps.discord_bot.keeper.keeper_views import change_ruling
from apps.discord_bot.keeper.roster_views import render_roster
from apps.discord_bot.keeper.rule_options import (
    FUMBLE_CHOICES, FUMBLE_COST_CHOICES, IMPROVEMENT_CHOICES, LUCK_CAP_CHOICES,
    PULP_ONLY_RULES, RULESET_CHOICES, TALENT_PICK_CHOICES, rules_changes,
)
from engine.discord import announcer, replies
from engine.discord.channels import LINKABLE, THREADS, LinkTarget, at_channel
from engine.discord.post_views import announce
from cocbot.campaigns.creation import heroes_over_talents
from cocbot.campaigns.keeper_sheet import keeper_change
from cocbot.campaigns.lifecycle import rename as rename_campaign
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.membership import KEEPER_ROLES, ROLE_KEEPER, Campaign
from apps.discord_bot.campaigns.rejoin import announce_join
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, NotFound
from engine.storage.channel_links import linked_channel, thread_parent
from engine.storage.connection import get_conn
from cocbot.db.repo_investigators import get as repo_get
from engine.text.i18n import Msg, localize, render
from cocbot.pulp.low_hp import keeper_set_low_hp
from cocbot.pulp.condition_text import unfit_line
from cocbot.rulesets import PULP, default_ruleset
from cocbot.ui.keeper_text import rules_summary
from engine.table.console_text import mention
from cocbot.campaigns.roster import public_join_notes
from engine.text.variant_text import notes_text, variant_name
from apps.discord_bot.play.sanity.game_day_views import day_command
from apps.discord_bot.play.luck.pulp_views import keeper_luck_recovery
from apps.discord_bot.play.rolls.improvement_views import keeper_development
from apps.discord_bot.play.wounds.rest_recovery_views import rest_command, recovery_command
from apps.discord_bot.keeper.sheet_and_check import sheet_command, check_command
from apps.discord_bot.keeper.party_views import party_command
from apps.discord_bot.sheet.sheet_pdf_command import keeper_pdf
from apps.discord_bot.play.rolls.check_subjects import subject_choices


CHECK_DIFFICULTIES = [app_commands.Choice(name="Regular", value="regular"),      # as /check's
                      app_commands.Choice(name="Hard", value="hard"),
                      app_commands.Choice(name="Extreme", value="extreme")]


class KeeperCog(CampaignCogBase, group_name="keeper", group_description="Keeper Console for campaigns you run"):
    def _resolve(self, interaction: discord.Interaction, campaign: Optional[str], roles=KEEPER_ROLES) -> Campaign:
        with get_conn(self.db_path) as conn:
            return resolve_campaign(CampaignService(conn), interaction.user.id,
                                    getattr(interaction, "channel_id", None), campaign, roles)

    @announcer.command(name="panel", description="Open the private Keeper Console")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def panel(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
            embed, view = render_roster(ctx, camp.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @announcer.command(name="invite", description="Invite a player (or approve their pending request)")
    @app_commands.describe(user="Player to invite", campaign=CAMPAIGN_DESC)
    async def invite(self, interaction: discord.Interaction, user: discord.User,
                     campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)

            def invite_player(conn):
                svc = CampaignService(conn)
                pending = {m.user_id: inv for m, inv in svc.pending(interaction.user.id, camp.id)}
                status = svc.invite(interaction.user.id, camp.id, user.id)
                inv = pending.get(str(user.id))
                notes = svc.join_warnings(camp.id, inv) if status == "active" and inv is not None else ()
                return status, inv, notes, svc.last_rejoin

            status, inv, notes, offers = press(ctx, interaction, camp.id, "invite", invite_player, target=user.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if status == "invited":
            text = render("kp_invited", ctx.lang, user=mention(user.id), campaign=camp.name)
        else:                                           # the hero who joins is named
            text = render("cs_k_invite_approved", ctx.lang, user=mention(user.id), campaign=camp.name,
                          name=inv.name if inv else "?")
        if notes:
            text += "\n" + notes_text(notes, ctx.lang)
        await replies.private(interaction, text)
        if status == "invited":                         # the player is told
            post = render("un_post_invited", ctx.lang, keeper=mention(interaction.user.id), user=mention(user.id),
                          campaign=camp.name)
        else:
            post = render("un_post_approved", ctx.lang, user=mention(user.id), name=inv.name if inv else "?",
                          campaign=camp.name)
            public = public_join_notes(notes)
            if public:
                post += "\n" + notes_text(public, ctx.lang)
        await announce_join(interaction, ctx, camp.id, post, offers)

    @announcer.command(name="remove", description="Remove a player from a campaign")
    @app_commands.describe(user="Player to remove", reason="Reason (kept in the campaign history)",
                           campaign=CAMPAIGN_DESC)
    async def remove(self, interaction: discord.Interaction, user: discord.User, reason: Optional[str] = None,
                     campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return

        await confirm_remove(interaction, ctx, camp, user, reason)

    @announcer.command(name="assistant", description="Grant or revoke assistant Keeper (primary Keeper only)")
    @app_commands.describe(user="User", enabled="True to grant, False to revoke", campaign=CAMPAIGN_DESC)
    async def assistant(self, interaction: discord.Interaction, user: discord.User, enabled: bool,
                        campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                CampaignService(conn).set_assistant(interaction.user.id, camp.id, user.id, enabled)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        code = "kp_assistant_added" if enabled else "kp_assistant_removed"
        await replies.private(interaction, render(code, ctx.lang, user=mention(user.id), campaign=camp.name))

    @announcer.command(name="channel", description="Link or unlink this channel (primary Keeper only)")
    @app_commands.describe(link="True to link this channel, False to unlink it", campaign=CAMPAIGN_DESC,
                           target="Channel, forum or thread in this server (defaults to here)")
    async def channel(self, interaction: discord.Interaction, link: bool, campaign: Optional[str] = None,
                      target: Optional[app_commands.Transform[object, LinkTarget]] = None) -> None:
        ctx = self.ctx(interaction)
        place = ctx.channel_id
        parent = thread_parent(place)
        if target is not None:
            guild = getattr(target, "guild_id", None) or getattr(getattr(target, "guild", None), "id", None)
            if not interaction.guild_id or guild != interaction.guild_id or getattr(target, "type", None) not in LINKABLE:
                await replies.private(interaction, render("channel_unresolved", ctx.lang))
                return
            place = target.id
            parent = target.parent_id if target.type in THREADS else None
        inherited = None
        removed = False
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                if link:
                    svc.link_channel(interaction.user.id, camp.id, place, guild_id=interaction.guild_id)
                else:
                    try:
                        svc.unlink_channel(interaction.user.id, camp.id, place)
                        removed = True
                    except NotFound as error:
                        # An inherited-only link belongs to the parent. Never delete it here.
                        effective = linked_channel(conn, place, parent)
                        if (getattr(error.args[0], "code", None) != "channel_not_linked" or not effective
                                or effective[0] != camp.id or effective[1] != str(parent)):
                            raise
                    if parent:
                        inherited = svc.campaign_for_channel(place, parent_id=parent)
        except CharacterError as e:
            if target is not None:
                text = replies.error_text(e, ctx.lang, ctx.db_path)
                await replies.private(interaction, f"<#{place}> {text}")
            else:
                await replies.reply_error(interaction, e, ctx.db_path)
            return
        lines = []
        if link or removed:
            code = "kp_channel_linked" if link else "kp_channel_unlinked"
            lines.append(render(code, ctx.lang, channel=f"<#{place}>", campaign=camp.name))
        if inherited:
            lines.append(render("kp_channel_inherited", ctx.lang, channel=f"<#{place}>",
                                parent=f"<#{parent}>", campaign=inherited.name))
        await replies.private(interaction, "\n".join(lines))

    @announcer.command(name="rules", description="Show or change campaign rules (changes: primary Keeper only)")
    @app_commands.describe(critical_max="Rolls at or under this are criticals (1 = RAW, up to 5)",
                           fumble="Fumble rule",
                           luck_spending="Optional rule: players may spend Luck to lower a roll",
                           campaign=CAMPAIGN_DESC,
                           ruleset="Standard 7e or Pulp Cthulhu (roll rules and Pulp Luck spends)",
                           luck_cap="Pulp option: most Luck one roll may take",
                           talents="Pulp option: talents per hero at creation (book: 2)",
                           certain_death="Pulp option: allow Avoiding Certain Death",
                           halve_sanity="Pulp option: allow halving a Sanity loss with Luck",
                           fumble_cost="Pulp option: Luck to ignore a fumble or malfunction",
                           other_rulesets="Let investigators of another ruleset join (their sheet, this campaign's rolls)",
                           skill_cap="Highest starting skill value at creation (30-200; 0 = no cap; default 80)",
                           talent_pick="Pulp: who picks the effect of Scary, Shadow and Handy (default the Keeper)",
                           improvement="Which skill rolls offer an improvement tick (default: successes, the book's rule)",
                           packages="Investigators may take an experience package at creation (default yes)",
                           age="Standard 7e: the age table changes characteristics at creation (default yes)",
                           low_hp="Pulp option: low-pulp hit points, (CON+SIZ)/10, for drafts made for it (default no)",
                           mythos_hardened="Mythos Hardened: Cthulhu Mythos above Sanity halves every later loss (default no)",
                           modern="Modern-day game: offer Computer Use and Electronics (default no: 1920s and Pulp)",
                           creation_log="Post saved creation steps in the campaign channel (default on)")
    @app_commands.choices(fumble=FUMBLE_CHOICES, ruleset=RULESET_CHOICES,
                          luck_cap=LUCK_CAP_CHOICES, fumble_cost=FUMBLE_COST_CHOICES, talent_pick=TALENT_PICK_CHOICES,
                          improvement=IMPROVEMENT_CHOICES)
    async def rules(self, interaction: discord.Interaction,
                    critical_max: Optional[app_commands.Range[int, 1, 5]] = None,
                    fumble: Optional[app_commands.Choice[str]] = None,
                    campaign: Optional[str] = None,
                    luck_spending: Optional[bool] = None,
                    ruleset: Optional[app_commands.Choice[str]] = None,
                    luck_cap: Optional[app_commands.Choice[int]] = None,
                    talents: Optional[app_commands.Range[int, 0, 4]] = None,
                    certain_death: Optional[bool] = None,
                    halve_sanity: Optional[bool] = None,
                    fumble_cost: Optional[app_commands.Choice[int]] = None,
                    other_rulesets: Optional[bool] = None,
                    skill_cap: Optional[app_commands.Range[int, 0, 200]] = None,
                    talent_pick: Optional[app_commands.Choice[str]] = None,
                    improvement: Optional[app_commands.Choice[str]] = None,
                    packages: Optional[bool] = None,
                    age: Optional[bool] = None,
                    low_hp: Optional[bool] = None,
                    mythos_hardened: Optional[bool] = None,
                    modern: Optional[bool] = None,
                    creation_log: Optional[bool] = None) -> None:
        ctx = self.ctx(interaction)
        pulp = {"ruleset": ruleset.value if ruleset else None, "luck_cap": luck_cap.value if luck_cap else None,
                "pulp_talents": talents, "pulp_avoid_death": certain_death, "pulp_halve_san": halve_sanity,
                "pulp_fumble_cost": fumble_cost.value if fumble_cost else None,
                "allow_other_ruleset": other_rulesets, "skill_cap": skill_cap,     # skill_cap
                "talent_pick": talent_pick.value if talent_pick else None,
                "improvement_on": improvement.value if improvement else None,
                "experience_packages": packages,
                "age_modifiers": age,
                "pulp_low_hp": low_hp,
                "mythos_hardened": mythos_hardened,
                "modern_game": modern, "creation_log": creation_log}
        changing = (critical_max is not None or fumble is not None
                    or luck_spending is not None or any(v is not None for v in pulp.values()))
        if changing:
            await replies.defer_private(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,) if changing else KEEPER_ROLES)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                before, removed, unfit = None, (), []
                hardened_now: list = []
                if changing:
                    _, before = svc.rules(interaction.user.id, camp.id)
                    # turning a Pulp-only setting off is never refused; turning one on is refused
                    # when the command leaves the campaign on standard 7e, in words true for where it stands now
                    pulp_only = [f for f in PULP_ONLY_RULES if pulp.get(f)]      # off: False, or 0 (ours)
                    if pulp_only and (ruleset.value if ruleset else before.ruleset) != PULP:
                        # refused in words, nothing stored or announced
                        from engine.errors import ValidationError
                        what = {c: ", ".join(render(f"sw_k_rule_{f}", c) for f in pulp_only) for c in ("en", "zh")}
                        raise ValidationError(Msg("cs_k_rules_pulp_only" if before.ruleset != PULP
                                                  else "fxclp_rules_pulp_only_switch", what=what, campaign=camp.name))
                    version, current = svc.set_rules(
                        interaction.user.id, camp.id, critical_max=critical_max,
                        fumble=fumble.value if fumble else None,
                        luck_spending=luck_spending, **pulp)
                    removed = svc.last_marks_removed            # marks the new ruleset has no rules for
                    unfit = svc.last_unfit                      # marks that no longer fit the sheet
                    hardened_now = list(svc.last_hardened)      # marked as the option came on
                else:
                    version, current = svc.rules(interaction.user.id, camp.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        text = render("kp_rules_now", ctx.lang, campaign=camp.name, version=version,
                      rules={c: rules_summary(current, c) for c in ("en", "zh")})
        ended = camp.status != "active"
        if ended:                                       # an ended campaign says so
            text += "\n" + render("cs_k_rules_ended", ctx.lang, campaign=camp.name, id=camp.id)
        elif current.ruleset == PULP or current.allow_other_ruleset:     # a plain 7e campaign reads as before
            text += "\n" + render("pp_kp_rules_other_on" if current.allow_other_ruleset else "pp_kp_rules_other_off",
                                  ctx.lang, ruleset={c: variant_name(current.ruleset, c) for c in ("en", "zh")})
        if before is not None and luck_spending is None and current.luck_spending and not before.luck_spending:
            # Luck spending came on without the Keeper setting it: only the move to Pulp does that
            # (book p. 60), so say why
            text += "\n" + render("pp_kp_rules_luck_on", ctx.lang)
        if talents is not None and current.ruleset == PULP:      # finished heroes above the new number
            with get_conn(self.db_path) as conn:
                over = heroes_over_talents(conn, camp.id, current.pulp_talents)
            if over:
                text += "\n" + render("sw_o_talents_heroes_over", ctx.lang, n=current.pulp_talents) + "".join(
                    f"\n• {name} ({have})" for name, have in over)
        if low_hp is not None and before is not None and current.pulp_low_hp != before.pulp_low_hp:
            # finished heroes keep their own hit points until the Keeper applies the setting to each
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                differ = [inv.name for inv in (repo_get(conn, p.investigator_id) for p in svc.active_participants(camp.id))
                          if inv is not None and inv.is_pulp and bool(inv.low_pulp_hp) != current.pulp_low_hp]
            if differ:
                text += "\n" + render("sw_p_rules_low_hp_heroes", ctx.lang) + "".join(f"\n• {n}" for n in differ)
        if removed:             # one name a line, so a long roster splits at a line, nothing cut
            both = {n for n, _, _ in unfit} & set(removed)     # then "Unconscious stays" is not said
            if current.ruleset != PULP:                        # marks 7e cannot have produced
                code = "sw_w_marks_unfit_7e"
            else:
                code = "fx3_marks_removed" if both else "fx_x_marks_removed"
            text += "\n" + render(code, ctx.lang) + "".join(f"\n• {n}" for n in removed)
        if unfit:
            text += "".join("\n" + unfit_line(n, hp, keys, ctx.lang) for n, hp, keys in unfit)
        if hardened_now:        # Cthulhu Mythos already above Sanity when the option came on
            text += "\n" + render("b16n_rules_hardened_now", ctx.lang) + "".join(f"\n• {n}" for n in hardened_now)
        text += "\n" + render("creation_log_on" if current.creation_log else "creation_log_off", ctx.lang)
        await replies.private(interaction, text)
        if before is not None and before != current:        # the table hears what changed, in one line
            post = render("sw_k_rules_post", ctx.lang, keeper=mention(interaction.user.id), campaign=camp.name,
                          changes={c: rules_changes(before, current, c) for c in ("en", "zh")})
            await announce(interaction, self.db_path, camp.id, post, ctx.lang)

    @announcer.command(name="luck_recovery", description="Roll Luck recovery for every investigator (Pulp: session start; 7e: after a session)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def luck_recovery(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await keeper_luck_recovery(interaction, ctx, camp)

    @announcer.command(name="development", description="Open the development phase: each player rolls their ticked skills")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def development(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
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
    @app_commands.describe(investigator="Investigator in the campaign", quiet=render("sfb_quiet", "both"),
                           campaign=CAMPAIGN_DESC, **ADJUST_DESCRIBE)
    async def adjust(self, interaction: discord.Interaction, investigator: str, hp: Optional[str] = None,
                     mp: Optional[str] = None, san: Optional[str] = None, luck: Optional[str] = None,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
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
    async def low_hp(self, interaction: discord.Interaction, investigator: str, on: bool,
                     campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        channel = getattr(interaction, "channel_id", None)
        try:
            camp = self._resolve(interaction, campaign, KEEPER_ROLES)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
                res = keeper_set_low_hp(conn, interaction.user.id, camp.id, iid, on)
                here = svc.campaign_for_channel(channel)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if not here or here.id != camp.id or not announcer.Receipt().ids:
            await replies.private(interaction, render("kp_applied", ctx.lang))
        if res.clamped is not None:
            await announcer.post(interaction, render("fx13p_low_hp_clamped", ctx.lang, kept=res.clamped, hp=res.hp_after))

    @announcer.command(name="sheet", description="See a participant's whole sheet (only you see it)")
    @app_commands.describe(investigator="Investigator in the campaign", campaign=CAMPAIGN_DESC)
    async def sheet(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        await sheet_command(self.db_path, interaction, investigator, campaign)

    @announcer.command(name="check", description="Roll a check for a participant that only you see")
    @app_commands.describe(investigator="Investigator in the campaign", subject=render("keeper_check_skill", "en"),
                           difficulty="Required difficulty (default Regular)", bonus="Bonus dice",
                           penalty="Penalty dice", campaign=CAMPAIGN_DESC)
    @app_commands.choices(difficulty=CHECK_DIFFICULTIES)
    async def check(self, interaction: discord.Interaction, investigator: str, subject: str,
                    difficulty: Optional[app_commands.Choice[str]] = None,
                    bonus: app_commands.Range[int, 0] = 0,
                    penalty: app_commands.Range[int, 0] = 0,
                    campaign: Optional[str] = None) -> None:
        await check_command(self.db_path, interaction, investigator, subject,
                            difficulty.value if difficulty else "regular", bonus, penalty, campaign)

    # the party readout (party_views) and its roll prompts (party_prompts)
    @announcer.command(name="party", description="The party's numbers for one skill or characteristic, high to low (private), with roll prompts")
    @app_commands.describe(what=render("keeper_party_skill", "en"))
    async def party(self, interaction: discord.Interaction, what: str) -> None:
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
    async def pdf(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        await keeper_pdf(self.db_path, interaction, investigator, campaign)

    # one skill or characteristic of a participant (cocbot.campaigns.keeper_sheet)
    @announcer.command(name="change", description=render("fx18z_cmd", "en"))
    @app_commands.describe(investigator="Investigator in the campaign", what=render("fx18z_what", "en"),
                           value=render("fx18z_value", "en"), reason="Why (kept in the campaign history)",
                           quiet=render("sfb_quiet", "both"), campaign=CAMPAIGN_DESC)
    async def change(self, interaction: discord.Interaction, investigator: str, what: str, value: str,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                camp = resolve_campaign(svc, interaction.user.id, ctx.channel_id, campaign, KEEPER_ROLES)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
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
        receipt = announcer.Receipt(interaction)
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
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                old, camp = rename_campaign(conn, interaction.user.id, camp.id, name,
                                            getattr(interaction, "guild_id", None))
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await replies.private(interaction, render("sw_k_renamed", ctx.lang, old=old, new=camp.name))
        await announce(interaction, self.db_path, camp.id,
                       render("sw_k_renamed_post", ctx.lang, keeper=mention(interaction.user.id), old=old,
                              new=camp.name), ctx.lang)

    @announcer.command(name="end", description="End (archive) a campaign: its investigators are released (asks first)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def end(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await confirm_end(interaction, ctx, camp)

    sheet.autocomplete("investigator")(_adjust_investigators)
    low_hp.autocomplete("investigator")(_adjust_investigators)
    check.autocomplete("investigator")(_adjust_investigators)
    pdf.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("what")(_change_what)
    party.autocomplete("what")(_party_what)

    for _cmd in (panel, invite, remove, luck_recovery, development, adjust, sheet, check, pdf, change, low_hp):
        _cmd.autocomplete("campaign")(CampaignCogBase.keeper_campaigns)
    for _cmd in (assistant, channel, rename, end):
        _cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    rules.autocomplete("campaign")(CampaignCogBase.keeper_campaigns)
    del _cmd


__all__: List[str] = ["KeeperCog"]
