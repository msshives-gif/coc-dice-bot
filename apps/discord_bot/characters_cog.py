"""`/character ...` slash commands: the player's personal investigator collection.

All responses that manage a collection are ephemeral (only the player sees
them). `/character view public:True` is the one deliberate exception, for
showing a sheet to the table.
"""
from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.views import (
    error_text,
    BioModal,
    ConfirmDeleteView,
    Ctx,
    delete_warning,
    render_collection,
    render_panel,
    reply_error,
    scope_label,
    service,
    sheet_embed,
)
from cocbot.characters.service import CharacterError, GLOBAL_SCOPE, guild_scope
from cocbot.db.connection import get_conn
from cocbot.db.repo_skill_defs import resolve_skill, search_skills
from cocbot.i18n import occupation_name, render

INVESTIGATOR_DESC = "Your investigator (name or pick from the list)"


class CharacterCog(commands.GroupCog, group_name="character", group_description="Manage your investigators"):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        from cocbot.preferences import get_language
        with get_conn(self.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        return Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
                   channel_id=getattr(interaction, "channel_id", None))

    # --- autocomplete --------------------------------------------------------
    async def _choices(self, interaction: discord.Interaction, current: str, archived: Optional[bool]):
        with service(self.ctx(interaction)) as svc:
            invs = svc.list(interaction.user.id, include_archived=archived is not False)
        if archived is True:
            invs = [i for i in invs if i.is_archived]
        elif archived is False:
            invs = [i for i in invs if not i.is_archived]
        cur = current.lower().strip()
        out: List[app_commands.Choice[str]] = []
        for inv in invs:
            if cur and cur not in inv.name.lower():
                continue
            label = f"{inv.name}" + (f" — {inv.occupation}" if inv.occupation else "") + f" (#{inv.id})"
            out.append(app_commands.Choice(name=label[:100], value=str(inv.id)))
        return out[:25]

    async def live_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=False)

    async def archived_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=True)

    async def any_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=None)

    def _ruleset_for(self, interaction: discord.Interaction) -> str:
        """The ruleset of the investigator a command is about (its investigator option, else the active
        one), for catalogue lookups; the default ruleset when there is none."""
        from cocbot.rulesets import default_ruleset
        ref = getattr(getattr(interaction, "namespace", None), "investigator", None)
        try:
            return self._resolve(interaction, ref or None).ruleset
        except CharacterError:
            return default_ruleset()

    async def skill_autocomplete(self, interaction: discord.Interaction, current: str):
        from cocbot.occupations.service import all_skill_keys
        from cocbot.preferences import get_language
        from cocbot.rulesets import default_ruleset
        from cocbot.specializations import held
        ref = getattr(getattr(interaction, "namespace", None), "investigator", None)
        try:
            inv = self._resolve(interaction, ref or None)
        except CharacterError:
            inv = None
        ruleset = inv.ruleset if inv is not None else default_ruleset()
        with get_conn(self.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            offered = set(all_skill_keys(conn, ruleset))     # Pulp-only skills for Pulp heroes only
            if inv is not None:
                offered.update(held(conn, inv.id))           # and the hero's own specializations
            found = search_skills(conn, current, 25, lang, only=offered)   # others never take a place
        return [app_commands.Choice(name=label[:100], value=key) for key, label in found[:25]]

    def _resolve(self, interaction: discord.Interaction, ref: Optional[str], include_archived: bool = False):
        """Explicit reference, else the active investigator for this context."""
        with service(self.ctx(interaction)) as svc:
            if ref:
                return svc.find(interaction.user.id, ref, include_archived=include_archived)
            inv = svc.active(interaction.user.id, interaction.guild_id)
            if inv is None:
                raise CharacterError("You have no active investigator here. Pick one with `/character select`, "
                                     "or name one in this command.")
            return inv

    # --- commands ------------------------------------------------------------
    @app_commands.command(name="create", description="Create a new investigator (opens a form)")
    @app_commands.describe(ruleset="Rules it uses (default: its campaign's, else the server's); a campaign that takes no other wins",
                           campaign="Campaign it is made for (default: this channel's, or your only one here)")
    @app_commands.choices(ruleset=[app_commands.Choice(name="Pulp Cthulhu", value="pulp"),
                                   app_commands.Choice(name="Call of Cthulhu 7e", value="coc7e")])
    async def create(self, interaction: discord.Interaction,
                     ruleset: Optional[app_commands.Choice[str]] = None, campaign: Optional[str] = None) -> None:
        """lane Ha: the campaign and the ruleset are decided before the form, which has to be the first answer
        (cocbot.campaigns.creation.plan_creation); a ruleset the campaign does not take is replaced by the campaign's
        (lane Hr), and the message after the form says so."""
        from cocbot.campaigns.creation import plan_creation
        ctx = self.ctx(interaction)
        chosen = ruleset.value if ruleset is not None else None
        try:
            with get_conn(self.db_path) as conn:
                plan = plan_creation(conn, interaction.user.id, interaction.guild_id, ctx.channel_id, campaign, chosen)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await interaction.response.send_modal(BioModal(
            ctx, None, from_panel=False, ruleset=plan.ruleset,
            campaign_id=plan.campaign.id if plan.campaign is not None else None, campaign_choices=plan.choices,
            campaign_name=plan.campaign.name if plan.campaign is not None else None, ruleset_asked=plan.asked))

    async def campaign_autocomplete(self, interaction: discord.Interaction, current: str):
        """lane Ha: "No campaign", then the campaigns the player may make an investigator for here."""
        from cocbot.campaigns.creation import NO_CAMPAIGN_OPTION, choosable_campaigns
        from cocbot.i18n import label
        ctx = self.ctx(interaction)
        with get_conn(self.db_path) as conn:
            found = choosable_campaigns(conn, interaction.user.id, interaction.guild_id)
        cur = current.lower().strip().lstrip("#")
        out = [app_commands.Choice(name=label("ha_no_campaign", ctx.lang, 100), value=NO_CAMPAIGN_OPTION)]
        out += [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))
                for c in found if not cur or cur in c.name.lower() or cur == str(c.id)]
        return out[:25]

    @app_commands.command(name="list", description="List your investigators and which one is active here")
    @app_commands.describe(show_archived="Include archived investigators")
    async def list_(self, interaction: discord.Interaction, show_archived: bool = False) -> None:
        embed, view = render_collection(self.ctx(interaction), show_archived)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="view", description="Show an investigator's sheet")
    @app_commands.describe(investigator=INVESTIGATOR_DESC, public="Post the sheet in the channel for everyone")
    async def view(self, interaction: discord.Interaction, investigator: Optional[str] = None,
                   public: bool = False) -> None:
        try:
            inv = self._resolve(interaction, investigator, include_archived=True)
            ctx = self.ctx(interaction)
            with service(ctx) as svc:
                embed = sheet_embed(svc, inv, interaction.guild_id, ctx.channel_id, ctx.lang)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        from apps.discord_bot.sheet_rest_views import SheetPagesView, player_loader     # lane B1: the sheet's pages
        view = SheetPagesView(interaction.user.id, ctx.lang, player_loader(ctx, inv.id))
        from apps.discord_bot.pulp_next import hold         # a public sheet loses its page buttons when time is up
        hold(view, await interaction.response.send_message(embed=embed, view=view, ephemeral=not public))

    @app_commands.command(name="pdf", description="Get an investigator's sheet as a filled PDF (only you see it)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def pdf(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        from apps.discord_bot.sheet_pdf_command import player_pdf          # lane P
        await player_pdf(self, interaction, investigator)

    @app_commands.command(name="edit", description="Open the sheet editor for an investigator")
    @app_commands.describe(investigator=INVESTIGATOR_DESC)
    async def edit(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        try:
            inv = self._resolve(interaction, investigator)
            embed, view = render_panel(self.ctx(interaction), inv.id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="select", description="Choose which investigator your rolls use")
    @app_commands.describe(
        investigator=INVESTIGATOR_DESC,
        everywhere="Set your default for all servers and DMs. A server where you chose someone else keeps that choice.",
    )
    async def select(self, interaction: discord.Interaction, investigator: str, everywhere: bool = False) -> None:
        try:
            with service(self.ctx(interaction)) as svc:
                inv = svc.find(interaction.user.id, investigator)
                svc.select(interaction.user.id, inv.id, interaction.guild_id, everywhere=everywhere)
                here, here_scope = svc.active_with_scope(interaction.user.id, interaction.guild_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        scope = GLOBAL_SCOPE if everywhere or interaction.guild_id is None else guild_scope(interaction.guild_id)
        msg = f"⭐ **{inv.name}** is now active {scope_label(scope)}."
        if here is not None and here.id != inv.id and here_scope and here_scope.startswith("guild:"):
            msg += (f"\nIn **this** server you previously chose **{here.name}**, and that still applies here. "
                    f"Use `/character unselect` to clear it so your default is used.")
        else:
            msg += " `/check` will use their values here."
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="unselect", description="Clear your investigator choice for this server (or your default)")
    @app_commands.describe(everywhere="Clear your default for all servers instead of this server's choice")
    async def unselect(self, interaction: discord.Interaction, everywhere: bool = False) -> None:
        with service(self.ctx(interaction)) as svc:
            existed = svc.clear_selection(interaction.user.id, interaction.guild_id, everywhere=everywhere)
            now = svc.active(interaction.user.id, interaction.guild_id)
        what = "your default" if everywhere or interaction.guild_id is None else "this server's choice"
        if not existed:
            msg = f"There was no {what} to clear."
        else:
            msg = f"Cleared {what}."
        msg += (f" `/check` here now uses **{now.name}**." if now
                else " You have no active investigator here; `/check` uses base values.")
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="skill", description="Set a trained skill value on an investigator")
    @app_commands.describe(skill="Skill name", value="Skill value (0-200); leave it out to clear the skill (back to base)",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one",
                           base="Base (0-99) of a new Fighting, Firearms or custom skill named here")
    async def skill(self, interaction: discord.Interaction, skill: str,
                    value: Optional[app_commands.Range[int, 0, 200]] = None,
                    investigator: Optional[str] = None,
                    base: Optional[app_commands.Range[int, 0, 99]] = None) -> None:
        try:
            inv = self._resolve(interaction, investigator)
            lang = self.ctx(interaction).lang
            with service(self.ctx(interaction)) as svc:
                from cocbot.specializations import names_for, own_language_label
                own = own_language_label(svc.conn, skill)     # "Language (Own) (English)": its name
                # read before the save, which may remove a specialization's definition (its last value)
                sd = resolve_skill("language_own" if own is not None else skill, conn=svc.conn)
                before = names_for(svc.conn, [sd.key], lang).get(sd.key) if sd is not None and own is None else None
                inv = svc.set_skill(interaction.user.id, inv.id, skill, value, base=base)
                sd = sd or resolve_skill(skill, conn=svc.conn)     # one defined by this save
                shown = before or (sd.display_name if sd else skill)
                if sd is not None and before is None:   # a specialization: the family in the viewer's language (G5)
                    shown = names_for(svc.conn, [sd.key], lang, investigator=inv).get(sd.key, shown)
                if own is not None:
                    shown = names_for(svc.conn, ["language_own"], lang, investigator=inv).get("language_own", shown)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        if own is not None and value is None:          # only the own language's name changed
            text = render("b2_own_named", lang, name=inv.name, skill=shown)
        elif value is None:                     # cleared: the receipt names it as it was stored (R5d)
            text = render("skill_cleared", lang, name=inv.name, skill=shown)
        else:
            text = f"📚 **{inv.name}**: {shown} = **{value}**"
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(name="tick", description="Set or clear a skill's improvement tick by hand")
    @app_commands.describe(skill="Skill name", ticked="True to tick it, False to clear the tick",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def tick(self, interaction: discord.Interaction, skill: str, ticked: bool = True,
                   investigator: Optional[str] = None) -> None:
        from cocbot.rolls.improvement import set_tick          # lane B3, K3
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            with service(ctx) as svc:
                inv, key, changed = set_tick(svc.conn, interaction.user.id, inv.id, skill, ticked)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        code = ("b3_tick_set" if ticked else "b3_tick_cleared") if changed else \
            ("b3_tick_unchanged_on" if ticked else "b3_tick_unchanged_off")
        from cocbot.i18n import localized_names
        with get_conn(self.db_path) as conn:
            names = localized_names(conn)
        await interaction.response.send_message(render(code, ctx.lang, names, name=inv.name, skill=key),
                                                ephemeral=True)

    @app_commands.command(name="development", description="Roll your investigator's ticked skills (outside a campaign)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def development(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        from apps.discord_bot.improvement_views import run_development     # lane B3, K4
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            text = run_development(self.db_path, interaction.user.id, inv.id, None, ctx.lang)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        from apps.discord_bot.pulp_cog import send_parts       # the whole result, in as many messages as it needs
        await send_parts(interaction, text, public=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="archive", description="Archive an investigator (reversible)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC)
    async def archive(self, interaction: discord.Interaction, investigator: str) -> None:
        try:
            with service(self.ctx(interaction)) as svc:
                inv = svc.archive(interaction.user.id, svc.find(interaction.user.id, investigator).id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        await interaction.response.send_message(
            f"🗄️ **{inv.name}** archived. Restore with `/character restore`.", ephemeral=True)

    @app_commands.command(name="restore", description="Restore an archived investigator")
    @app_commands.describe(investigator="An archived investigator")
    async def restore(self, interaction: discord.Interaction, investigator: str) -> None:
        try:
            with service(self.ctx(interaction)) as svc:
                inv = svc.restore(interaction.user.id,
                                  svc.find(interaction.user.id, investigator, include_archived=True).id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        await interaction.response.send_message(f"♻️ **{inv.name}** restored.", ephemeral=True)

    @app_commands.command(name="copy", description="Save a separate copy of one of your investigators")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one",
                           name="The copy's name (default: the name with (copy) after it)")
    async def copy(self, interaction: discord.Interaction, investigator: Optional[str] = None,
                   name: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            src = self._resolve(interaction, investigator, include_archived=True)
            with service(ctx) as svc:
                new = svc.copy(interaction.user.id, src.id, name)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await interaction.response.send_message(render("un_copy_made", ctx.lang, copy=new.name, name=src.name),
                                                ephemeral=True)

    @app_commands.command(name="delete", description="Permanently delete an archived investigator")
    @app_commands.describe(investigator="An archived investigator")
    async def delete(self, interaction: discord.Interaction, investigator: str) -> None:
        ctx = self.ctx(interaction)
        try:
            with service(ctx) as svc:
                inv = svc.find(interaction.user.id, investigator, include_archived=True)
                if not inv.is_archived:
                    raise CharacterError("Only archived investigators can be deleted. Archive it first.")
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx(interaction))
            return
        await interaction.response.send_message(delete_warning(inv.name, ctx.lang), view=ConfirmDeleteView(ctx, inv),
                                                ephemeral=True)

    # --- occupation-based creation (Milestone 2) ------------------------------
    async def occupation_autocomplete(self, interaction: discord.Interaction, current: str):
        from cocbot.occupations import catalogue
        from cocbot.ui.creation_text import occupation_label
        from cocbot.preferences import get_language
        ruleset = self._ruleset_for(interaction)          # Pulp heroes see Pulp occupations first
        with get_conn(self.db_path) as conn:
            found = catalogue.search(conn, interaction.user.id, current, 25, ruleset=ruleset)
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        return [app_commands.Choice(name=occupation_label(o, lang)[:100], value=str(o.id)) for o in found]

    @app_commands.command(name="creation", description="Open the occupation & skill-point creation steps")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def creation(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        from apps.discord_bot.creation_views import open_creation
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await open_creation(interaction, ctx, inv.id, edit=False)

    @app_commands.command(name="occupation", description="Choose an investigator's occupation (searchable)")
    @app_commands.describe(occupation="Occupation",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def occupation(self, interaction: discord.Interaction, occupation: str,
                         investigator: Optional[str] = None) -> None:
        from apps.discord_bot.creation_views import creation, render_step
        from cocbot.characters.service import InvalidState
        from cocbot.occupations import catalogue
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            with creation(ctx) as (_, svc):
                try:
                    inv = svc.set_occupation(ctx.owner_id, inv.id, occupation)
                    occ = svc.occupation_of(inv)
                    content = render("occ_set", ctx.lang, name=occupation_name(occ, ctx.lang))
                    step, state = None, {}
                except InvalidState as e:
                    if getattr(e.args[0] if e.args else None, "code", None) != "confirm_occupation_change":
                        raise
                    target = catalogue.find(svc.conn, ctx.owner_id, occupation, ruleset=inv.ruleset)
                    content = error_text(e, ctx).removeprefix("⚠️ ")
                    step, state = "occupation", {"pending": target.id}
            embed, view = render_step(ctx, inv.id, step, **state)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await interaction.response.send_message(content=content, embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="allocate", description="Spend creation skill points on one skill")
    @app_commands.describe(skill="Skill",
                           occupation_points="Occupation points on this skill (omit to keep, 0 to clear)",
                           interest_points="Personal interest points on this skill (omit to keep, 0 to clear)",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    async def allocate(self, interaction: discord.Interaction, skill: str,
                       occupation_points: Optional[app_commands.Range[int, 0, 99]] = None,
                       interest_points: Optional[app_commands.Range[int, 0, 99]] = None,
                       investigator: Optional[str] = None) -> None:
        from apps.discord_bot.creation_views import _archetype_name, creation
        from cocbot.i18n import skill_names
        from cocbot.occupations.service import BatchRejected
        from cocbot.ui.creation_text import budget_line
        ctx = self.ctx(interaction)
        if occupation_points is None and interest_points is None:
            await interaction.response.send_message("Give occupation_points and/or interest_points.", ephemeral=True)
            return
        try:
            inv = self._resolve(interaction, investigator)
            with creation(ctx) as (_, svc):
                # the skill and its name, read before the save: it may remove a definition (G5)
                sd = resolve_skill(skill, conn=svc.conn)
                names = skill_names(svc.conn, ctx.lang)
                inv = svc.allocate(ctx.owner_id, inv.id, skill, occupation_points, interest_points)
                check = svc.check_for(inv)
        except BatchRejected as e:
            if len(e.result.errors) > 1:      # lane Ha2: several errors, each in the reader's language
                from cocbot.i18n import localize, localized_names
                with get_conn(self.db_path) as conn:
                    names = localized_names(conn)
                text = "\n".join(localize(m, ctx.lang, names) for m in e.result.errors)
                await interaction.response.send_message(f"⚠️ {text}"[:2000], ephemeral=True)
                return
            await reply_error(interaction, e, ctx)
            return
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        value = inv.skills.get(sd.key) if sd else None
        shown = value if value is not None else render("value_base", ctx.lang)
        await interaction.response.send_message(
            render("alloc_reply", ctx.lang, inv=inv.name, skill=names.get(sd.key, skill) if sd else skill, value=shown)
            + "\n" + budget_line(check, ctx.lang, inv.is_pulp, _archetype_name(inv)), ephemeral=True)

    # autocomplete wiring
    create.autocomplete("campaign")(campaign_autocomplete)
    creation.autocomplete("investigator")(live_autocomplete)
    occupation.autocomplete("investigator")(live_autocomplete)
    occupation.autocomplete("occupation")(occupation_autocomplete)
    allocate.autocomplete("investigator")(live_autocomplete)
    allocate.autocomplete("skill")(skill_autocomplete)
    view.autocomplete("investigator")(live_autocomplete)
    pdf.autocomplete("investigator")(live_autocomplete)           # lane P
    edit.autocomplete("investigator")(live_autocomplete)
    select.autocomplete("investigator")(live_autocomplete)
    skill.autocomplete("investigator")(live_autocomplete)
    skill.autocomplete("skill")(skill_autocomplete)
    tick.autocomplete("investigator")(live_autocomplete)          # lane B3
    tick.autocomplete("skill")(skill_autocomplete)
    development.autocomplete("investigator")(live_autocomplete)
    archive.autocomplete("investigator")(live_autocomplete)
    restore.autocomplete("investigator")(archived_autocomplete)
    delete.autocomplete("investigator")(archived_autocomplete)
    copy.autocomplete("investigator")(any_autocomplete)
