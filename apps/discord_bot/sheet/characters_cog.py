"""`/character ...` slash commands: the player's personal investigator collection.

All responses that manage a collection are ephemeral (only the player sees
them). `/character view public:True` is the one deliberate exception, for
showing a sheet to the table.
"""
from __future__ import annotations

from typing import List, Optional

from engine.discord import open_build as sharing
from engine.discord import announcer, replies, sheet_editor, sheet_open, sheets
from cocbot.sheet.sections import TOKEN
from engine.discord.channels import at_channel
import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.posts.panels import Ctx, ctx_for, service
from apps.discord_bot.play.draft_pick import with_draft
from cocbot.characters.acting import SeveralDrafts
from cocbot.characters.models import STATUS_READY, STATUS_DRAFT
from apps.discord_bot.sheet.editor import CreateModal, check_line, render_panel, selection_notice
from cocbot.characters import journal
from apps.discord_bot.posts.option_labels import guard_labels, value_for
from cocbot.characters.collection import suggestions
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from cocbot.db.repo_skill_defs import resolve_skill, search_skills
from engine.text.i18n import Msg, render, label, localize
from cocbot.ui.editor import follow_lines
from cocbot.ui.creation_text import occupation_title, occupation_label
from cocbot.rulesets import default_ruleset
from cocbot.occupations.choices import all_skill_keys
from cocbot.specializations import held
from cocbot.campaigns import modern
from cocbot.campaigns.questions import withdraw_forms
from cocbot.campaigns.creation import plan_creation, NO_CAMPAIGN_OPTION, choosable_campaigns
from cocbot.campaigns.checks import roller_investigator
from cocbot.rolls.improvement import set_tick
from cocbot.skill_names import skill_name
from cocbot.occupations import catalogue
from apps.discord_bot.sheet.sheet_pdf_command import player_pdf
from apps.discord_bot.sheet.sheet_import_command import import_command
from apps.discord_bot.play.rolls.improvement_views import run_development
from apps.discord_bot.creation.creation_views import render_step
from apps.discord_bot.creation.points_views import command_preview
from apps.discord_bot.creation.occupation_views import require_occupation

INVESTIGATOR_DESC = "Your investigator (name or pick from the list)"


class CharacterCog(commands.GroupCog, group_name="character", group_description="Manage your investigators"):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        lang = replies.language(self.db_path, interaction)
        return ctx_for(self.db_path, interaction, lang)

    # --- autocomplete --------------------------------------------------------
    def _listed(self, interaction, current, archived, *, read=False, ready=False):
        from apps.discord_bot.posts.option_labels import labels, numbered
        ctx = self.ctx(interaction)
        with service(ctx) as svc:
            owned = svc.list(interaction.user.id, include_archived=archived is not False)
            visible = [i for i in owned if archived is None or i.is_archived == archived]
            if ready:
                visible = [i for i in visible if i.status == STATUS_READY]
            rows = []
            for inv in visible:
                title = occupation_title(svc.conn, inv, ctx.lang)
                label = inv.name + (f" — {title}" if title else "")
                rows.append((str(inv.id), inv.name, numbered(label, inv.id)))
            if read:
                rows.extend((str(i.id), i.name, i.name) for i in owned if i not in visible)
                return labels(rows, read=current)
            by_id = {c.value: c for c in labels(rows)}
            return [by_id[str(i.id)] for i in suggestions(visible, current)[:25]]

    async def _choices(self, interaction, current, archived):
        return self._listed(interaction, current, archived)

    def _investigator(self, interaction, text, archived=False):
        if text and (" (#" in text or len(text.strip()) == 100 or archived is not False and not text.isdigit()):
            return self._listed(interaction, text, archived, read=True)
        return text

    async def live_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=False)

    async def ready_autocomplete(self, interaction: discord.Interaction, current: str):
        return self._listed(interaction, current, False, ready=True)

    async def archived_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=True)

    async def any_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._choices(interaction, current, archived=None)

    @at_channel(1)
    async def skill_autocomplete(self, interaction: discord.Interaction, current: str):
        return self._skills(interaction, current)

    async def allocation_autocomplete(self, interaction: discord.Interaction, current: str):
        return self._skills(interaction, current)

    def _skill(self, interaction, text, inv):
        if " / " in text or len(text.strip()) == 100:
            return value_for(text, self._skill_list(interaction, "", inv, limit=None))
        return text

    def _skills(self, interaction, current):
        ref = getattr(getattr(interaction, "namespace", None), "investigator", None)
        try:
            inv = self._resolve(interaction, self._investigator(interaction, ref))
        except (CharacterError, SeveralDrafts):
            inv = None
        return self._skill_list(interaction, current, inv)

    def _skill_list(self, interaction, current, inv, limit=25):
        ruleset = inv.ruleset if inv is not None else default_ruleset()
        with get_conn(self.db_path) as conn:
            lang = replies.language(conn, interaction)
            offered = set(all_skill_keys(conn, ruleset))     # Pulp-only skills for Pulp heroes only
            if inv is not None:
                offered -= modern.hidden(conn, inv)
                offered.update(held(conn, inv.id))           # and the hero's own specializations
            found = search_skills(conn, current, limit or len(offered), lang, only=offered)   # others never take a place
        return [app_commands.Choice(name=label[:100], value=key) for key, label in found[:limit]]

    def _resolve(self, interaction: discord.Interaction, ref: Optional[str], include_archived: bool = False):
        """Explicit character commands can still edit a sheet outside the current campaign."""
        ctx = self.ctx(interaction)
        with service(ctx) as svc:
            if ref:
                return svc.find(interaction.user.id, ref, include_archived=include_archived)
            inv = roller_investigator(svc.conn, ctx.owner_id, ctx.guild_id, ctx.channel_id, ambiguity="ask")
            if inv is None:
                raise CharacterError(Msg("no_investigator"))
            return inv

    # --- commands ------------------------------------------------------------
    @announcer.command(name="create", description="Create a new investigator (opens a form)")
    @app_commands.describe(ruleset="Rules it uses (default: its campaign's, else the server's); a campaign that takes no other wins",
                           campaign="Campaign it is made for (default: this channel's, or your only one here)",
                           open_build="Everyone here can see personal details, edit and finish. Use a private server channel.")
    @app_commands.choices(ruleset=[app_commands.Choice(name="Pulp Cthulhu", value="pulp"),
                                   app_commands.Choice(name="Call of Cthulhu 7e", value="coc7e")])
    async def create(self, interaction: discord.Interaction,
                     ruleset: Optional[app_commands.Choice[str]] = None, campaign: Optional[str] = None,
                     open_build: bool = False) -> None:
        """The campaign and the ruleset are decided before the form, which has to be the first answer
        (cocbot.campaigns.creation.plan_creation); a ruleset the campaign does not take is replaced by the campaign's,
        and the message after the form says so."""
        ctx = self.ctx(interaction)
        if open_build and not interaction.guild_id:
            return await sharing.notice(interaction, "build_server")
        chosen = ruleset.value if ruleset is not None else None
        try:
            with get_conn(self.db_path) as conn:
                if campaign and not campaign.strip().isdigit():
                    found = choosable_campaigns(conn, interaction.user.id, interaction.guild_id)
                    if not any(c.name.strip().casefold() == campaign.strip().casefold() for c in found):
                        campaign = value_for(campaign, self._campaign_list(ctx, found, ""))
                plan = plan_creation(conn, interaction.user.id, interaction.guild_id, ctx.channel_id, campaign, chosen)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await interaction.response.send_modal(CreateModal(
            ctx, ruleset=plan.ruleset, open_build=open_build,
            campaign_id=plan.campaign.id if plan.campaign is not None else None, campaign_choices=plan.choices,
            campaign_name=plan.campaign.name if plan.campaign is not None else None, ruleset_asked=plan.asked))

    async def campaign_autocomplete(self, interaction: discord.Interaction, current: str):
        """Suggest campaigns by name or number and filter the opt-out too."""
        ctx = self.ctx(interaction)
        with get_conn(self.db_path) as conn:
            found = choosable_campaigns(conn, interaction.user.id, interaction.guild_id)
        return self._campaign_list(ctx, found, current)[:25]

    def _campaign_list(self, ctx, found, current):
        typed = current.strip().casefold()
        cur = typed.removeprefix("#")
        matches = [c for c in found if not cur or cur == str(c.id) or cur in c.name.casefold()]
        matches.sort(key=lambda c: (cur != str(c.id), cur != c.name.casefold()))
        out = [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id)) for c in matches]
        none = label("ha_no_campaign", ctx.lang, 100)
        option = app_commands.Choice(name=none, value=NO_CAMPAIGN_OPTION)
        if not typed:
            return [option, *out]
        if typed in none.casefold() or typed == NO_CAMPAIGN_OPTION:
            out.append(option)
        return out

    @announcer.command(name="list", defer_private=True, description="List your investigators and which one is active here")
    @app_commands.describe(show_archived="Include archived investigators")
    async def list_(self, interaction: discord.Interaction, show_archived: bool = False) -> None:
        await sheets.collection(interaction, category="" if show_archived else "live")

    @announcer.command(name="view", description="Show an investigator's sheet")
    @app_commands.describe(investigator=INVESTIGATOR_DESC, public="Post the sheet in the channel for everyone")
    @with_draft
    @guard_labels
    async def view(self, interaction: discord.Interaction, investigator: Optional[str] = None,
                   public: bool = False) -> None:
        investigator = self._investigator(interaction, investigator, False)
        try:
            inv = self._resolve(interaction, investigator, include_archived=True)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        # The shared sheet: its tabs answer only the person who asked; a public sheet's go when their time is up.
        await sheet_open.open_page(interaction, inv.id, public=public)

    @announcer.command(name="pdf", description="Get an investigator's sheet as a filled PDF (only you see it)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    @with_draft
    @guard_labels
    async def pdf(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        await player_pdf(self, interaction, investigator)

    @announcer.command(name="import", description="Make a new draft from a filled-in sheet PDF (only you see the reply)")
    @app_commands.describe(sheet="The filled-in fillable sheet as a PDF: standard 7e or Pulp Cthulhu, as /character pdf makes")
    async def import_(self, interaction: discord.Interaction, sheet: discord.Attachment) -> None:
        await import_command(self, interaction, sheet)

    @announcer.command(name="edit", description="Open the sheet editor for an investigator")
    @app_commands.describe(investigator=INVESTIGATOR_DESC)
    @with_draft
    @guard_labels
    async def edit(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        try:
            inv = self._resolve(interaction, investigator, include_archived=bool(investigator))
            if inv.is_archived:
                return await replies.private(interaction, render("screen_restore", self.ctx(interaction).lang, id=inv.id))
            def draw():
                return "", *render_panel(self.ctx(interaction), inv.id)
            if await sharing.resume(interaction, inv.id, draw, path=self.db_path):
                return
            _, embed, view = draw()
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @announcer.command(name="select", description="Choose which investigator your rolls use")
    @app_commands.describe(
        investigator=INVESTIGATOR_DESC,
        everywhere="Set your default for all servers and DMs. A server where you chose someone else keeps that choice.",
    )
    @guard_labels
    async def select(self, interaction: discord.Interaction, investigator: str, everywhere: bool = False) -> None:
        investigator = self._investigator(interaction, investigator, False)
        ctx = self.ctx(interaction)
        try:
            with service(ctx) as svc:
                inv = svc.find(interaction.user.id, investigator)
                if inv.status == STATUS_DRAFT:
                    embed, view = render_panel(ctx, inv.id)
                    return await replies.private(interaction, "", view, embed=embed)
                journal.select(ctx.db_path, inv.id, interaction.guild_id, everywhere=everywhere)
                notice = selection_notice(svc, ctx, everywhere)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        await replies.private(interaction, notice)

    @announcer.command(name="unselect", description="Clear your investigator choice for this server (or your default)")
    @app_commands.describe(everywhere="Clear your default for all servers instead of this server's choice")
    async def unselect(self, interaction: discord.Interaction, everywhere: bool = False) -> None:
        ctx = self.ctx(interaction)
        with service(ctx) as svc:
            existed = svc.clear_selection(interaction.user.id, interaction.guild_id, everywhere=everywhere)
            check = check_line(svc.conn, ctx)
        if everywhere or ctx.guild_id is None:
            key = "sheet_cleared_default" if existed else "sheet_no_default"
        else:
            key = "sheet_cleared_server" if existed else "sheet_no_server_choice"
        await replies.private(interaction, render(key, ctx.lang) + " " + check)

    @announcer.command(name="skill", description="Set a trained skill value on an investigator")
    @app_commands.describe(skill=render("skill_command_name", "en"), value="Skill value (0-200); leave it out to clear the skill (back to base)",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one",
                           base="Base (0-99) of a new Fighting, Firearms or custom skill named here")
    @with_draft
    @guard_labels
    async def skill(self, interaction: discord.Interaction, skill: str,
                    value: Optional[app_commands.Range[int, 0, 200]] = None,
                    investigator: Optional[str] = None,
                    base: Optional[app_commands.Range[int, 0, 99]] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        try:
            inv = self._resolve(interaction, investigator)
            lang = self.ctx(interaction).lang
            with service(self.ctx(interaction), atomic=True) as svc:
                from cocbot.specializations import names_for, own_language_label
                skill = self._skill(interaction, skill, inv)
                own = own_language_label(svc.conn, skill)     # "Language (Own) (English)": its name
                # read before the save, which may remove a specialization's definition (its last value)
                sd = resolve_skill("language_own" if own is not None else skill, conn=svc.conn)
                before = names_for(svc.conn, [sd.key], lang).get(sd.key) if sd is not None and own is None else None
                inv = svc.set_skill(interaction.user.id, inv.id, skill, value, base=base)
                if svc.sheet_changed:
                    withdraw_forms(svc.conn, "sheet.skill", interaction.user.id, inv.id)
                follow = follow_lines(svc.conn, svc.sheet_follow, inv.name, lang)
                sd = sd or resolve_skill(skill, conn=svc.conn)     # one defined by this save
                shown = before or (sd.display_name if sd else skill)
                if sd is not None and before is None:   # a specialization: the family in the viewer's language
                    shown = names_for(svc.conn, [sd.key], lang, investigator=inv).get(sd.key, shown)
                if own is not None:
                    shown = names_for(svc.conn, ["language_own"], lang, investigator=inv).get("language_own", shown)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if not svc.sheet_changed:
            text = render("sheet_unchanged", lang)
        elif inv.status == STATUS_READY:
            text = f"**{inv.name}** · " + render("kp_applied", lang)
        elif own is not None and value is None:          # only the own language's name changed
            text = render("b2_own_named", lang, name=inv.name, skill=shown)
        elif value is None:                     # cleared: the receipt names it as it was stored
            text = render("skill_cleared", lang, name=inv.name, skill=shown)
        else:
            text = f"📚 **{inv.name}**: {shown} = **{value}**"
        text = "\n".join([text, *follow])
        await replies.private(interaction, text)

    @announcer.command(name="tick", description="Set or clear a skill's improvement tick by hand")
    @app_commands.describe(skill=render("skill_tick_name", "en"), ticked="True to tick it, False to clear the tick",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    @with_draft
    @guard_labels
    async def tick(self, interaction: discord.Interaction, skill: str, ticked: bool = True,
                   investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            with service(ctx, atomic=True) as svc:
                skill = self._skill(interaction, skill, inv)
                inv, key, changed = set_tick(svc.conn, interaction.user.id, inv.id, skill, ticked)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if changed:
            await replies.private(interaction, f"**{inv.name}** · " + render("kp_applied", ctx.lang))
            if ticked:
                from apps.discord_bot.play.rolls.tick_posts import refresh_marked
                await refresh_marked(interaction, ctx.db_path, inv, key)
            return
        code = "b3_tick_unchanged_on" if ticked else "b3_tick_unchanged_off"
        with get_conn(self.db_path) as conn:
            # Use the same names as the tick lines.
            shown = {c: skill_name(conn, key, c) for c in ("en", "zh")}
        await replies.private(interaction, render(code, ctx.lang, name=inv.name, skill=shown))

    @announcer.command(name="development", description="Roll your investigator's ticked skills (outside a campaign)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    @with_draft
    @guard_labels
    async def development(self, interaction: discord.Interaction, investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            text = run_development(self.db_path, interaction.user.id, inv.id, None, ctx.lang)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        from apps.discord_bot.play.luck.pulp_cog import send_result
        # Send the whole result across as many messages as needed.
        await send_result(interaction, text, public=True, allowed_mentions=discord.AllowedMentions.none())

    @announcer.command(name="archive", description="Archive an investigator (reversible)")
    @app_commands.describe(investigator=INVESTIGATOR_DESC)
    @guard_labels
    async def archive(self, interaction: discord.Interaction, investigator: str) -> None:
        investigator = self._investigator(interaction, investigator, False)
        try:
            with service(self.ctx(interaction)) as svc:
                notices = []
                inv = svc.archive(interaction.user.id, svc.find(interaction.user.id, investigator).id,
                                  notices=notices, review=True)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if not inv.is_archived:
            return await sheet_editor.write(interaction, character=inv.id, key="archive", revision=inv.rev, token=TOKEN)
        from engine.discord import transfer
        await transfer.retired(interaction, inv.id, "archived", path=self.db_path)
        text = f"🗄️ **{inv.name}** archived. Restore with `/character restore`."
        if notices:
            text += "\n" + localize(notices[0], self.ctx(interaction).lang)
        await replies.private(interaction, text)

    @announcer.command(name="restore", description="Restore an archived investigator")
    @app_commands.describe(investigator="An archived investigator")
    @guard_labels
    async def restore(self, interaction: discord.Interaction, investigator: str) -> None:
        investigator = self._investigator(interaction, investigator, True)
        try:
            with service(self.ctx(interaction)) as svc:
                inv = svc.restore(interaction.user.id,
                                  svc.find(interaction.user.id, investigator, include_archived=True).id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        await replies.private(interaction, render("editor_restored", self.ctx(interaction).lang, name=inv.name))

    @announcer.command(name="copy", description="Save a separate copy of one of your investigators")
    @app_commands.describe(investigator=INVESTIGATOR_DESC + " — defaults to your active one",
                           name="The copy's name (default: the name with (copy) after it)")
    @with_draft
    @guard_labels
    async def copy(self, interaction: discord.Interaction, investigator: Optional[str] = None,
                   name: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, None)
        ctx = self.ctx(interaction)
        try:
            src = self._resolve(interaction, investigator, include_archived=True)
            with service(ctx) as svc:
                inv = svc.copy(interaction.user.id, src.id, name)
                from cocbot.occupations.creation_steps import draft_direction
                direction = draft_direction(svc.conn, inv)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if inv.status == STATUS_DRAFT:
            next_step = render("screen_resume_creation", ctx.lang, id=inv.id, control=direction)
            notice = f"📎 **{src.name}** → **{inv.name}**\n{next_step}\n" + render("draft_inactive", ctx.lang)
        else:
            notice = render("un_copy_made", ctx.lang, copy=inv.name, name=src.name)
        await replies.private(interaction, notice)

    @announcer.command(name="delete", description="Permanently delete an archived investigator")
    @app_commands.describe(investigator="An archived investigator")
    @guard_labels
    async def delete(self, interaction: discord.Interaction, investigator: str) -> None:
        investigator = self._investigator(interaction, investigator, True)
        ctx = self.ctx(interaction)
        try:
            with service(ctx) as svc:
                inv = svc.find(interaction.user.id, investigator, include_archived=True)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        await sheets.delete(interaction, inv.id)

    # --- occupation-based creation ------------------------------
    @at_channel(1)
    async def occupation_autocomplete(self, interaction: discord.Interaction, current: str):
        ref = getattr(getattr(interaction, "namespace", None), "investigator", None)
        try:
            inv = self._resolve(interaction, self._investigator(interaction, ref))
        except (CharacterError, SeveralDrafts):
            inv = None
        with get_conn(self.db_path) as conn:
            found = (catalogue.for_investigator(conn, inv, getattr(interaction, "channel_id", None), current, limit=25)
                     if inv else catalogue.search(conn, interaction.user.id, current, 25, ruleset=default_ruleset()))
            lang = replies.language(conn, interaction)
        return self._occupations(found, lang)

    def _occupations(self, found, lang):
        return [app_commands.Choice(name=occupation_label(o, lang)[:100], value=str(o.id)) for o in found]

    @announcer.command(name="occupation", description="Choose an investigator's occupation (searchable)")
    @app_commands.describe(occupation="Occupation",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    @with_draft
    @guard_labels
    async def occupation(self, interaction: discord.Interaction, occupation: str,
                         investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        ctx = self.ctx(interaction)
        try:
            inv = self._resolve(interaction, investigator)
            if not occupation.strip().isdigit():
                with get_conn(self.db_path) as conn:
                    from cocbot.campaigns.creation import pulp_occupation_fallback
                    rules = "pulp" if pulp_occupation_fallback(conn, inv, ctx.channel_id) else inv.ruleset
                    found = catalogue.search(conn, inv.owner_user_id, "", limit=-1, ruleset=rules)
                    occupation = value_for(occupation, self._occupations(found, ctx.lang))
            # the occupation's card with Take and Back, as the Occupation step shows it; nothing is set yet
            def validate(tx):
                require_occupation(tx, inv, ctx.channel_id, occupation)

            def draw():
                return "", *render_step(ctx, inv.id, "occupation", card=occupation)
            if await sharing.resume(interaction, inv.id, draw, path=self.db_path, validate=validate):
                return
            _, embed, view = draw()
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @announcer.command(name="allocate", description="Spend creation skill points on one skill")
    @app_commands.describe(skill=render("skill_command_name", "en"),
                           occupation_points="Occupation points on this skill (omit to keep, 0 to clear)",
                           interest_points="Personal interest points on this skill (omit to keep, 0 to clear)",
                           investigator=INVESTIGATOR_DESC + " — defaults to your active one")
    @with_draft
    @guard_labels
    async def allocate(self, interaction: discord.Interaction, skill: str,
                       occupation_points: Optional[app_commands.Range[int, 0, 99]] = None,
                       interest_points: Optional[app_commands.Range[int, 0, 99]] = None,
                       investigator: Optional[str] = None) -> None:
        investigator = self._investigator(interaction, investigator, False)
        ctx = self.ctx(interaction)
        if occupation_points is None and interest_points is None:
            await replies.private(interaction, render("draft_allocate_missing", ctx.lang))
            return
        try:
            inv = self._resolve(interaction, investigator)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        # The same preview as the points boxes. Only Save applies the changes.
        await command_preview(interaction, ctx, inv.id, self._skill(interaction, skill, inv), occupation_points, interest_points)

    # autocomplete wiring
    create.autocomplete("campaign")(campaign_autocomplete)
    occupation.autocomplete("investigator")(live_autocomplete)
    occupation.autocomplete("occupation")(occupation_autocomplete)
    allocate.autocomplete("investigator")(live_autocomplete)
    allocate.autocomplete("skill")(allocation_autocomplete)
    view.autocomplete("investigator")(live_autocomplete)
    pdf.autocomplete("investigator")(live_autocomplete)
    edit.autocomplete("investigator")(live_autocomplete)
    select.autocomplete("investigator")(ready_autocomplete)
    skill.autocomplete("investigator")(live_autocomplete)
    skill.autocomplete("skill")(skill_autocomplete)
    tick.autocomplete("investigator")(live_autocomplete)
    tick.autocomplete("skill")(skill_autocomplete)
    development.autocomplete("investigator")(live_autocomplete)
    archive.autocomplete("investigator")(live_autocomplete)
    restore.autocomplete("investigator")(archived_autocomplete)
    delete.autocomplete("investigator")(archived_autocomplete)
    copy.autocomplete("investigator")(any_autocomplete)
