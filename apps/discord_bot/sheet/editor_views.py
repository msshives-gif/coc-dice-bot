"""Edit an investigator's sheet and open the forms for creating or updating it.

All game/ownership logic lives in ``cocbot.characters.service``; these classes
only collect input, call the service with the *interacting* user's ID, and
render the result. Every component re-checks that the clicking user is the
owner, even though panels are sent ephemerally.
"""
from __future__ import annotations

from typing import Optional, Tuple

import discord

from engine.discord import replies
from engine.discord.channels import at_channel
from apps.discord_bot.campaigns.join_views import offer_join
from apps.discord_bot.creation.creation_views import finish_copy_line, render_step
from apps.discord_bot.posts.panels import Ctx, OwnedModal, OwnedView, service
from apps.discord_bot.posts.questions import Decision, Question
from engine.discord.screen_tags import tag
from apps.discord_bot.campaigns.campaign_context import campaign_context_for
from apps.discord_bot.sheet.sheet_view import owner_sheet
from engine.discord.sheet_page import card

from cocbot.characters import journal
from cocbot.sheet.sections import edit_notice
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import check_current, playing_campaign
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render, localize, label as _label, render as _render
from cocbot.mechanics import generation, arrangement
from cocbot.campaigns.creation import talents_in_force
from cocbot.campaigns.checks import roller_investigator
from cocbot.campaigns.service import CampaignService
from cocbot.export.sheet_import import finish_warnings, kind_label, warning_lines
from cocbot.pulp import data
from cocbot.characters import experience

# "Finish unchecked" (no occupation chosen) only certifies the characteristics: its message is
# engine.text.i18n "b16p1_finished_basic" (in the viewer's language).


def check_line(conn, ctx, *, kept=False):
    """Which investigator /check uses here: in a campaign's channel the one joined with, and why."""
    playing = CampaignService(conn).context(ctx.owner_id, ctx.channel_id)
    if playing:
        return render("sheet_check_campaign", ctx.lang, name=playing.investigator.name, campaign=playing.campaign.name)
    here = roller_investigator(conn, ctx.owner_id, ctx.guild_id, ctx.channel_id)
    if here is None:
        return render("sheet_check_base", ctx.lang)
    return render("sheet_check_kept" if kept else "sheet_check_here", ctx.lang, name=here.name)


def selection_notice(svc, ctx, everywhere=False):
    # A redelivered press can refer to a choice since replaced or cleared.
    choices = svc.selections(ctx.owner_id, ctx.guild_id)
    default = everywhere or ctx.guild_id is None
    selected = choices["default" if default else "server"]
    if selected is None:
        notice = render("sheet_no_default" if default else "sheet_no_server_choice", ctx.lang)
        return notice + " " + check_line(svc.conn, ctx)
    key = "sheet_selected_default" if default else "sheet_selected_server"
    notice = render(key, ctx.lang, name=selected.name)
    server = choices.get("server")
    if default and server and server.id != selected.id:
        notice += " " + render("sheet_server_override", ctx.lang, name=server.name)
    return notice + " " + check_line(svc.conn, ctx, kept=True)


def render_panel(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "EditorView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        notice = localize(edit_notice(inv), ctx.lang)
        page = owner_sheet(svc.conn, inv, ctx.guild_id, ctx.channel_id, ctx.lang, notice=notice)
        embed = card(page, page.lines)          # the sheet's first page, as the shared sheet draws it
        in_campaign = campaign_context_for(svc, inv, ctx.channel_id) is not None
    return embed, EditorView(ctx, inv, in_campaign=in_campaign)


@at_channel(0, autocomplete=False)
async def show_stale(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, redraw=None) -> None:
    """The one handler for a screen that was out of date (StaleScreen; docs/PULP.md "Out-of-date screens"):
    nothing was saved, the player is told so, and the current version of the same screen is drawn in its
    place (``redraw``, returning an embed and a view that carry the new revision). When that screen can no
    longer be drawn (a draft finished or switched elsewhere) the sheet editor is drawn instead."""
    shown = None
    for attempt in (redraw, lambda: render_panel(ctx, investigator_id)):
        if attempt is None:
            continue
        try:
            shown = attempt()
            break
        except CharacterError:
            continue
    embed, view = shown if shown is not None else (None, None)
    content = render("screen_stale", ctx.lang)
    if interaction.response.is_done():
        await interaction.edit_original_response(content=content, embed=embed, view=view)
    else:
        await interaction.response.edit_message(content=content, embed=embed, view=view)


async def refresh_panel(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                        content: Optional[str] = None) -> None:
    embed, view = render_panel(ctx, investigator_id)
    await interaction.response.edit_message(content=content, embed=embed, view=view)


# --- modals -------------------------------------------------------------------

class BioModal(OwnedModal):
    """Create a new investigator (investigator_id=None) or edit biography."""

    def __init__(self, ctx: Ctx, inv: Optional[Investigator] = None, from_panel: bool = True,
                 ruleset: Optional[str] = None, campaign_id: Optional[int] = None, campaign_choices: int = 0,
                 campaign_name: Optional[str] = None, ruleset_asked: Optional[str] = None):
        super().__init__(ctx, label("b16p1_new_inv_title", ctx.lang, 45) if inv is None
                         else label("b16p1_bio_title", ctx.lang, 45, name=inv.name),
                         None if inv is None else inv.id, from_panel, None if inv is None else inv.rev)
        self.ruleset = ruleset      # new investigators only; None = default_ruleset()
        # new investigators only: the campaign /character create decided, and how many it could choose from
        self.campaign_id, self.campaign_choices = campaign_id, campaign_choices
        self.campaign_name, self.campaign_gone = campaign_name, False      # closed before the form came back
        self.ruleset_asked = ruleset_asked      # the ruleset option the campaign's replaced (None: none)
        self.name_input = self.add_text(label("con1d_name", ctx.lang, 45), inv.name if inv else None, required=True,
                                        max_length=64)
        title_hint = label("bio_occupation_example", ctx.lang, 100) if inv is None or inv.status == STATUS_DRAFT else None
        self.occupation_input = self.add_text(label("con1d_occupation", ctx.lang, 45), inv.occupation if inv else None,
                                              placeholder=title_hint)
        self.age_input = self.add_text(label("con1d_age", ctx.lang, 45), inv.age if inv else None, max_length=3,
                                       placeholder=label("bio_age_example", ctx.lang, 100))
        self.residence_input = self.add_text(label("con1d_residence", ctx.lang, 45), inv.residence if inv else None)
        self.birthplace_input = self.add_text(label("con1d_birthplace", ctx.lang, 45), inv.birthplace if inv else None)

    def bio_values(self) -> dict:
        """What the form saves on an existing investigator (the Age step's question repeats it)."""
        return dict(name=self.name_input.value, occupation=self.occupation_input.value, age=self.age_input.value,
                    residence=self.residence_input.value, birthplace=self.birthplace_input.value)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if self.investigator_id is not None:      # an age change that undoes an applied band asks first
            self.compare_first()
            from apps.discord_bot.creation.age_views import asks_first
            if await asks_first(interaction, self.ctx, self.investigator_id, self.rev, self.bio_values(),
                                self.redraw):
                return
        await super().on_submit(interaction)

    async def apply(self, svc: InvestigatorService) -> Investigator:
        bio = dict(occupation=self.occupation_input.value, age=self.age_input.value,
                   residence=self.residence_input.value, birthplace=self.birthplace_input.value)
        if self.investigator_id is None:
            inv = svc.create(self.ctx.owner_id, self.name_input.value, self.ruleset,
                             creation_campaign_id=self.campaign_id, **bio)
            # gone or archived since the command: the service made it for no campaign (its rule)
            self.campaign_gone = self.campaign_id is not None and inv.creation_campaign_id is None
            # First investigator in this context becomes active automatically.
            if svc.active(self.ctx.owner_id, self.ctx.guild_id) is None:
                svc.select(self.ctx.owner_id, inv.id, self.ctx.guild_id)
            return inv
        return svc.update_bio(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev,
                              name=self.name_input.value, **bio)

    def created_message(self, inv: Investigator) -> Optional[str]:
        from apps.discord_bot.creation.pulp_options import rules_name
        rules = render("pc_created_rules", self.ctx.lang, rules=rules_name(inv.ruleset, self.ctx.lang))
        from apps.discord_bot.creation.campaign_choice_views import created_campaign_line, created_override_line
        if self.campaign_gone:
            line = render("ha_created_gone", self.ctx.lang, campaign=self.campaign_name or "?")
        else:
            line = created_campaign_line(self.ctx, inv, self.campaign_choices)
        if line:
            rules += "\n" + line
        if self.ruleset_asked:
            rules += "\n" + created_override_line(self.ctx.lang, inv, self.ruleset_asked, self.campaign_name or "?",
                                                   self.campaign_gone)
        if inv.is_pulp:
            from apps.discord_bot.creation.pulp_options import knacks_text
            with get_conn(self.ctx.db_path) as conn:      # the number of talents THIS draft takes
                knacks = knacks_text(talents_in_force(conn, inv), self.ctx.lang)
            return render("pc_created_pulp", self.ctx.lang, name=inv.name, knacks=knacks, id=inv.id) + "\n" + rules
        return render("b16p1_created_draft", self.ctx.lang, name=inv.name, id=inv.id) + "\n" + rules

    def created_screen(self, inv: Investigator) -> Tuple[discord.Embed, discord.ui.View]:
        """A new Pulp hero opens on the first creation step, the archetype (docs/PULP.md 1.1); a standard
        7e investigator's first step, the characteristics, is on the sheet editor."""
        if inv.is_pulp:
            return render_step(self.ctx, inv.id, "archetype")
        return render_panel(self.ctx, inv.id)


class ReviewBioModal(BioModal):
    """Edit basics opened from Review (the age a package needs): saved, then Review is drawn again."""

    def redraw(self):
        return render_step(self.ctx, self.investigator_id, "review")

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()
        from apps.discord_bot.creation.age_views import asks_first
        # Ask before an age change undoes a band.
        if await asks_first(interaction, self.ctx, self.investigator_id, self.rev, self.bio_values(), self.redraw):
            return
        try:
            with service(self.ctx) as svc:
                await self.apply(svc)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        embed, view = self.redraw()
        notice = None if svc.sheet_changed else render("sheet_unchanged", self.ctx.lang)
        await interaction.response.edit_message(content=notice, embed=embed, view=view)


class CharacteristicsModal(Question, OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator, keys: Tuple[str, ...]):
        super().__init__(ctx, label("sheet_chars_title", ctx.lang, 45, name=inv.name), inv.id, rev=inv.rev)
        self.inputs = {}
        formulas = generation.formulas(inv.ruleset, inv.core_characteristic if inv.is_pulp else None)
        for key in keys:
            current = inv.luck if key == "LUCK" else inv.characteristics.get(key)
            if inv.is_pulp:      # Pulp dice and the quick-fire hint (docs/PULP.md 1.3, 1.5, 1.18)
                from apps.discord_bot.creation.pulp_options import characteristic_input
                field, placeholder = characteristic_input(inv, key, ctx.lang)
            else:
                field = label("sheet_char_roll", ctx.lang, 45, stat=Msg("res_luck") if key == "LUCK" else key,
                              formula=formulas[key])
                placeholder = generation.characteristic_range(inv, key)     # 0-200 for POW, SIZ
            ti = self.add_text(field, current, max_length=3, placeholder=placeholder)
            self.inputs[key] = ti

        self.ask(ctx.db_path, "sheet.characteristics", "opener", user=ctx.owner_id, investigator=inv.id,
                 channel=ctx.channel_id, sets={"luck": inv.luck} if "LUCK" in keys else None,
                 data=dict(rev=inv.rev, guild=ctx.guild_id, keys=keys))

    async def apply(self, svc: InvestigatorService) -> Investigator:
        return svc.set_characteristics(
            self.ctx.owner_id, self.investigator_id, {k: ti.value for k, ti in self.inputs.items()},
            expect_rev=self.rev,
        )


class SkillModal(Question, OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, label("sheet_skill_title", ctx.lang, 45, name=inv.name), inv.id, rev=inv.rev)
        self.skill_input = self.add_text(label("picker_search_label", ctx.lang, 45), required=True, max_length=60,
                                         placeholder=label("picker_search_example", ctx.lang, 100))
        hint = "0-200" if inv.status == STATUS_DRAFT else label("tr3_skill_public", ctx.lang, 100)
        self.value_input = self.add_text(label("sheet_skill_value", ctx.lang, 45), max_length=3, placeholder=hint)
        self.base_input = self.add_text(label("b2_base_label", ctx.lang, 45), max_length=2,
                                        placeholder=label("b2_base_form_ph", ctx.lang, 100),
                                        description=label("hint_skill_base", ctx.lang, 100))
        self.ask(ctx.db_path, "sheet.skill", "opener", user=ctx.owner_id, investigator=inv.id,
                 channel=ctx.channel_id, data=dict(rev=inv.rev, guild=ctx.guild_id))

    async def apply(self, svc: InvestigatorService) -> Investigator:
        return svc.set_skill(self.ctx.owner_id, self.investigator_id, self.skill_input.value, self.value_input.value,
                             expect_rev=self.rev, base=self.base_input.value or None)


class ResourcesModal(Question, OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, label("sheet_resources_title", ctx.lang, 45, name=inv.name), inv.id, rev=inv.rev)
        d = inv.derived()
        hp_label = label("sheet_full" if d.hp_max is not None else "sheet_need_hp", ctx.lang, 45, stat="HP", max=d.hp_max)
        mp_label = label("sheet_full" if d.mp_max is not None else "sheet_need_mp", ctx.lang, 45, stat="MP", max=d.mp_max)
        self.hp_input = self.add_text(hp_label, inv.hp_current, max_length=3)
        self.mp_input = self.add_text(mp_label, inv.mp_current, max_length=3)
        # a draft's blank SAN keeps following starting Sanity; a finished one's blank is POW now
        # (less an experience package's Sanity), as the writer restores it
        if inv.status == STATUS_DRAFT or d.san_start is None:
            san_label = label("cs_p_san_blank_draft", ctx.lang, 45, max=d.san_max)
        else:
            san_label = label("cs_p_san_blank_ready", ctx.lang, 45, max=d.san_max,
                               value=max(0, min(d.san_start - inv.experience_san, d.san_max)))
        self.san_input = self.add_text(san_label, inv.san_current, max_length=3)
        self.luck_input = self.add_text(label("res_luck", ctx.lang, 45), inv.luck, required=True, max_length=3)

        self.ask(ctx.db_path, "sheet.resources", "opener", user=ctx.owner_id, investigator=inv.id,
                 sets=dict(hp=inv.hp, mp=inv.mp, san=inv.san, luck=inv.luck),
                 channel=ctx.channel_id, data=dict(rev=inv.rev, guild=ctx.guild_id))

    async def apply(self, svc: InvestigatorService) -> Investigator:
        return svc.set_resources(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev, hp=self.hp_input.value,
                                 mp=self.mp_input.value, san=self.san_input.value, luck=self.luck_input.value)


# --- views --------------------------------------------------------------------

async def ask_before_roll(interaction: discord.Interaction, ctx: Ctx, iid: int, rev: int) -> bool:
    """Both creation routes must ask before a full roll replaces even one entered value."""
    with service(ctx) as svc:
        check_current(svc.conn, iid, rev)
        inv = svc.get(ctx.owner_id, iid, include_archived=False)
        has_values = any(v is not None for v in inv.characteristics.values()) or inv.luck is not None
        no_core = inv.is_pulp and not inv.core_characteristic
        if not has_values and not no_core:
            return False
    embed, panel = render_panel(ctx, iid)
    view = EditorView(ctx, inv, confirm="roll", in_campaign=panel.in_campaign)
    content = _render("b16p1_roll_replaces", ctx.lang)
    if no_core:
        content = render("pc_roll_no_arch", ctx.lang, formula=generation.CORE_FORMULA)
        if has_values:
            content += "\n" + render("pc_roll_overwrite", ctx.lang)
        view.roll_button.label = label("pc_btn_roll_anyway", ctx.lang, EditorView.LABEL_MAX)
    await interaction.response.edit_message(content=content, embed=embed, view=view)
    return True


class EditorView(Question, OwnedView):
    """The investigator sheet editor: one button per step of the sheet.

    Laid out for a phone (LAYOUT): row 0 is the creation path in order, row 1 typing values by hand,
    row 2 the rest. Labels stay within LABEL_MAX characters so a phone does not cut them off."""

    LABEL_MAX = 20
    LAYOUT = (
        ("archetype_button", "roll_button", "arrange_button", "talents_button", "creation_button"),
        ("bio_button", "chars1_button", "chars2_button", "skill_button", "resources_button"),
        # Campaign (drafts only) fits row 2: a draft shows Rules or Pulp options, never both, and Finish
        # stays last
        ("select_button", "rules_button", "pulp_options_button", "campaign_button", "archive_button", "finish_button"),
        ("story_button", "point_buy_button", "quick_fire_button"),   # drafts' other methods
    )

    def __init__(self, ctx: Ctx, inv: Investigator, confirm: Optional[str] = None, in_campaign: bool = False):
        super().__init__(ctx)
        self.inv = inv
        self.rev = inv.rev
        self.in_campaign = in_campaign
        self.playing = self._playing(ctx, inv)
        if in_campaign:
            # HP/MP/SAN/Luck of a participant are changed with /adjust in its campaign's channel
            self.resources_button.disabled = True
            self.resources_button.label = _label("un_btn_adjust_here", ctx.lang, self.LABEL_MAX)
        elif self.playing:
            self.resources_button.disabled = True
            self.resources_button.label = _label("un_btn_resources", ctx.lang, self.LABEL_MAX)
        if self.playing:
            self.chars2_button.label = "INT-EDU"        # Luck changes with /adjust in the campaign's channel
        self.confirm = confirm  # "roll" | "archive" when awaiting a second click
        draft = inv.status == STATUS_DRAFT
        if inv.is_archived:
            for child in list(self.children):
                self.remove_item(child)
            return
        self._build(ctx, inv, confirm, draft)
        if confirm == "finish":
            Decision(self.finish_button).ask(ctx.db_path, "sheet.finish", "opener", user=ctx.owner_id,
                investigator=inv.id, channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev,
                confirm=confirm, in_campaign=in_campaign))
        if self.roll_button in self.children:
            Decision(self.roll_button).ask(ctx.db_path, "sheet.roll", "opener", user=ctx.owner_id, investigator=inv.id,
                                           channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev,
                                           confirm=confirm, in_campaign=in_campaign))
        self._lay_out()
        if not draft and not inv.believer:
            self.belief_button = discord.ui.Button(label=_label("fx17c3_choose", ctx.lang, 80), row=3)
            self.belief_button.callback = self._belief
            self.add_item(self.belief_button)
        tag(self, "edit", inv.id)

    async def _belief(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.sanity.belief_views import choose
        await choose(interaction, self.ctx, self.inv.id)

    @staticmethod
    def _playing(ctx: Ctx, inv: Investigator) -> Optional[str]:
        """The active campaign the hero plays in (its HP, MP, SAN and Luck change only there), or None."""
        with get_conn(ctx.db_path) as conn:
            return playing_campaign(conn, inv.id)

    @staticmethod
    def _campaign_control(ctx: Ctx, inv: Investigator) -> bool:
        from apps.discord_bot.creation.campaign_choice_views import campaign_control_shown
        with get_conn(ctx.db_path) as conn:
            return campaign_control_shown(conn, inv, ctx.owner_id, ctx.guild_id)

    def _lay_out(self) -> None:
        """Put the buttons still on the editor in LAYOUT's rows and order."""
        kept = set(self.children)
        self.clear_items()
        for row, names in enumerate(self.LAYOUT):
            for name in names:
                item = getattr(self, name)
                if item in kept:
                    item.row = row
                    self.add_item(item)

    def _build(self, ctx: Ctx, inv: Investigator, confirm: Optional[str], draft: bool) -> None:
        self.arrange_button.label = _label("arr_btn", ctx.lang, self.LABEL_MAX)
        self.finish_button.label = _label("btn_finish_unchecked", ctx.lang, self.LABEL_MAX)
        self.story_button.label = _label("tr3_story_route", ctx.lang, self.LABEL_MAX)
        self.point_buy_button.label = _label("sw_p_btn_point_buy", ctx.lang, self.LABEL_MAX)
        self.quick_fire_button.label = _label("sw_p_btn_quick_fire", ctx.lang, self.LABEL_MAX)
        if not draft or inv.is_pulp:
            self.remove_item(self.point_buy_button)       # the Pulp book gives no point buy (cocbot.mechanics.methods)
        if not draft:
            self.remove_item(self.quick_fire_button)
        if not draft or arrangement.live_rolls(inv) is None:
            self.remove_item(self.arrange_button)     # nothing the bot rolled is on the sheet to rearrange
        self.campaign_button.label = _label("ha_btn_campaign", ctx.lang, self.LABEL_MAX)
        if not draft or not self._campaign_control(ctx, inv):     # no campaign to choose, none held
            self.remove_item(self.campaign_button)
        if not draft:
            self.remove_item(self.roll_button)
            self.remove_item(self.finish_button)
            self.remove_item(self.creation_button)
        elif inv.occupation_id:
            # Occupation-based creation: finishing happens on the Review step (with its
            # reconcile and unspent-points confirmations); skills come from points only.
            self.finish_button.label = "Review & finish"
            self.skill_button.disabled = True
        if confirm == "roll":
            self.roll_button.label = "Confirm re-roll"
            self.roll_button.style = discord.ButtonStyle.danger
        if confirm == "archive":
            self.archive_button.label = "Confirm archive"
            self.archive_button.style = discord.ButtonStyle.danger
        if confirm == "finish":          # finishing as a basic sheet, either ruleset
            self.finish_button.label = label("pc_btn_finish_basic_confirm", ctx.lang, self.LABEL_MAX)
            self.finish_button.style = discord.ButtonStyle.danger
        if inv.is_complete is False:
            self.finish_button.disabled = True
        self._ruleset_buttons(inv, draft)

    def _ruleset_buttons(self, inv: Investigator, draft: bool) -> None:
        """A standard 7e draft gets only the ruleset switch; a Pulp hero gets Archetype and Talents
        (drafts, on the creation row) and the Pulp options panel (docs/PULP.md 1.2, 1.8, 1.19)."""
        lang = self.ctx.lang
        keep = set()
        if not inv.is_pulp:
            if draft:
                keep.add(self.rules_button)
        else:
            keep.add(self.pulp_options_button)
            if draft:
                keep.update((self.archetype_button, self.talents_button))
            elif self.in_campaign:
                self.pulp_options_button.disabled = True
        for b in (self.rules_button, self.archetype_button, self.talents_button, self.pulp_options_button):
            if b not in keep:
                self.remove_item(b)
        n = self.LABEL_MAX
        self.rules_button.label = label("pc_btn_rules_short", lang, n)
        self.archetype_button.label = label("pc_btn_archetype", lang, n)
        self.talents_button.label = label("pc_btn_talents", lang, n)
        self.pulp_options_button.label = label("pc_btn_options", lang, n)

    # Decorator rows match LAYOUT; _lay_out sets the order within each row.
    @discord.ui.button(label="Bio", style=discord.ButtonStyle.secondary, emoji="🪪", row=1)
    async def bio_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(BioModal(self.ctx, self._fresh()))

    @discord.ui.button(label="STR-APP", style=discord.ButtonStyle.primary, row=1)
    async def chars1_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            CharacteristicsModal(self.ctx, self._fresh(), ("STR", "CON", "SIZ", "DEX", "APP")))

    @discord.ui.button(label="INT-Luck", style=discord.ButtonStyle.primary, row=1)
    async def chars2_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        fresh = self._fresh()
        keys = ("INT", "POW", "EDU") if self._playing(self.ctx, fresh) else ("INT", "POW", "EDU", "LUCK")
        await interaction.response.send_modal(CharacteristicsModal(self.ctx, fresh, keys))

    @discord.ui.button(label="Roll", style=discord.ButtonStyle.secondary, emoji="🎲", row=0)
    async def roll_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.confirm != "roll" and await ask_before_roll(interaction, self.ctx, self.inv.id, self.rev):
            return
        with button.question.answering(interaction, "roll"), service(self.ctx) as svc:
            inv = svc.roll_characteristics(self.ctx.owner_id, self.inv.id, expect_rev=self.rev)
        if inv.is_pulp:
            from apps.discord_bot.creation.pulp_creation_views import rolled_text
            await refresh_panel(interaction, self.ctx, inv.id, content=rolled_text(inv, self.ctx.lang))
            return
        await refresh_panel(interaction, self.ctx, inv.id,
                            content=render("b16p1_rolled_standard", self.ctx.lang) + "\n" + render("arr_hint", self.ctx.lang))

    @discord.ui.button(label="Point buy", style=discord.ButtonStyle.secondary, emoji="🧮", row=3)
    async def point_buy_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        await interaction.response.send_modal(MethodModal(self.ctx, self._fresh(), "point_buy"))

    @discord.ui.button(label="Quick fire", style=discord.ButtonStyle.secondary, emoji="⚡", row=3)
    async def quick_fire_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        await interaction.response.send_modal(MethodModal(self.ctx, self._fresh(), "quick_fire"))

    @discord.ui.button(label="Rearrange", style=discord.ButtonStyle.secondary, emoji="🔀", row=0)
    async def arrange_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.arrange_views import show_arrange
        await show_arrange(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Skill", style=discord.ButtonStyle.primary, emoji="📚", row=1)
    async def skill_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SkillModal(self.ctx, self._fresh()))

    @discord.ui.button(label="HP·MP·SAN", style=discord.ButtonStyle.secondary, emoji="❤️", row=1)
    async def resources_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self._in_campaign() or self._playing(self.ctx, self.inv):
            # changed with /adjust in the campaign's channel now: this editor was drawn before the hero joined
            self._compare_first()
            await refresh_panel(interaction, self.ctx, self.inv.id)
            return
        await interaction.response.send_modal(ResourcesModal(self.ctx, self._fresh()))

    @discord.ui.button(label=render("tr3_story_route", "en"), style=discord.ButtonStyle.secondary, emoji="📖", row=3)
    async def story_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.sheet.sheet_pages import open_story
        await open_story(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Make active", style=discord.ButtonStyle.success, emoji="⭐", row=2)
    async def select_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        result = journal.select(self.ctx.db_path, self.inv.id, self.ctx.guild_id, expect_rev=self.rev)
        with service(self.ctx) as svc:
            notice = selection_notice(svc, self.ctx)
        if result.status == "replayed":
            # Building another EditorView would persist a new question on a retry.
            await interaction.response.edit_message(content=notice)
            return
        await refresh_panel(interaction, self.ctx, self.inv.id, content=notice)

    @discord.ui.button(label="Occupation & skills", style=discord.ButtonStyle.primary, emoji="🧭", row=0)
    async def creation_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Finish unchecked", style=discord.ButtonStyle.success, emoji="✅", row=2)
    async def finish_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.inv.occupation_id:
            from apps.discord_bot.creation.creation_views import open_creation
            await open_creation(interaction, self.ctx, self.inv.id, "review")
            return
        if self.confirm == "finish":
            self._compare_first()           # the second press finishes; it reads the sheet first
        fresh = self._fresh()
        if self.confirm != "finish":
            # Both rulesets confirm first: a basic sheet skips the creation checks; say
            # which (Pulp), and how to get them.
            embed, _ = render_panel(self.ctx, fresh.id)
            view = EditorView(self.ctx, fresh, confirm="finish", in_campaign=self._in_campaign())
            if fresh.is_pulp:
                requirements = ", ".join(f"{arch.name} → {data.talent(key).name}"
                                         for arch in data.archetypes().values() for key in arch.required_talents)
                content = render("pc_basic_finish_warning", self.ctx.lang, requirements=requirements)
            else:
                content = render("basic_finish_warning", self.ctx.lang)
            if fresh.imported_sheet:          # the warnings it finishes with, by their number
                with service(self.ctx) as svc:
                    n = len(finish_warnings(svc.conn, fresh))
                    lines = warning_lines(svc.conn, fresh, "en" if self.ctx.lang == "both" else self.ctx.lang, 1200)
                content = "\n".join([render("b16i_editor_finish", self.ctx.lang, n=n,     # the list too
                                            kind={c: localize(kind_label(fresh), c) for c in ("en", "zh")}),
                                     *lines, content])
            if fresh.experience_package:          # the package's age is checked at Finish
                p = experience.package(fresh.experience_package)
                age = experience.age_problem(fresh, p) if p is not None else None
                if age is not None:
                    content += "\n❌ " + localize(age, self.ctx.lang)
            await interaction.response.edit_message(content=content[:2000], embed=embed, view=view)
            return
        with button.question.answering(interaction, "finish"), service(self.ctx) as svc:
            inv = svc.finalize(self.ctx.owner_id, self.inv.id, confirm_unspent=bool(fresh.imported_sheet),
                               expect_rev=self.rev)
            saved = svc.finish_copy
        if inv.creation_validated:
            from apps.discord_bot.creation.creation_views import creation_finished_text
            message = creation_finished_text(inv.name, self.ctx.lang, inv.is_pulp)
        else:
            message = render("b16p1_finished_basic", self.ctx.lang, name=inv.name,
                             age_note=Msg("basic_age_pulp" if inv.is_pulp else "basic_age_7e"))
            if inv.is_pulp:
                message += "\n" + render("pc_basic_finished_unchecked", self.ctx.lang)
        message += finish_copy_line(inv, saved, self.ctx.lang)
        await refresh_panel(interaction, self.ctx, inv.id, content=message)
        await offer_join(interaction, self.ctx, inv.id)


    @discord.ui.button(label="Archive", style=discord.ButtonStyle.secondary, emoji="🗄️", row=2)
    async def archive_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.confirm != "archive":
            embed, _ = render_panel(self.ctx, self.inv.id)
            await interaction.response.edit_message(
                content="Archiving hides this investigator and clears it as active. "
                        "You can restore it later with `/character restore`. Click again to confirm.",
                embed=embed, view=EditorView(self.ctx, self._fresh(), confirm="archive",
                                              in_campaign=self._in_campaign()))
            return
        with service(self.ctx) as svc:
            inv = svc.archive(self.ctx.owner_id, self.inv.id, expect_rev=self.rev)
        await refresh_panel(interaction, self.ctx, inv.id, content=f"🗄️ **{inv.name}** archived.")

    # Ruleset and Pulp hero controls (labels set in _ruleset_buttons).
    @discord.ui.button(label="Rules", style=discord.ButtonStyle.secondary, emoji="⚙️", row=2)
    async def rules_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.pulp_options import show_ruleset
        await show_ruleset(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Archetype", style=discord.ButtonStyle.primary, emoji="🦸", row=0)
    async def archetype_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id, "archetype")

    @discord.ui.button(label="Talents", style=discord.ButtonStyle.primary, emoji="✨", row=0)
    async def talents_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id, "talents")

    @discord.ui.button(label="Pulp options", style=discord.ButtonStyle.secondary, emoji="⚙️", row=2)
    async def pulp_options_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.pulp_options import show_options
        await show_options(interaction, self.ctx, self.inv.id)     # in a campaign or not: read there

    # row 3 while every button is first added (six would not fit row 2); _lay_out moves it to row 2 (LAYOUT)
    @discord.ui.button(label="Campaign", style=discord.ButtonStyle.secondary, emoji="🎯", row=3)
    async def campaign_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation.campaign_choice_views import show_campaign_choice
        await show_campaign_choice(interaction, self.ctx, self.inv.id, "editor")

    def _fresh(self) -> Investigator:
        with service(self.ctx) as svc:
            return svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)

    def _in_campaign(self) -> bool:
        """Whether the hero plays in this channel's campaign now, read from storage: a screen this editor draws
        again or opens shows what the current sheet allows, not what this one did when it was drawn."""
        with service(self.ctx) as svc:
            return campaign_context_for(svc, svc.get(self.ctx.owner_id, self.inv.id), self.ctx.channel_id) is not None

    def _compare_first(self) -> None:
        """StaleScreen when this editor is out of date (check_current): before a callback that checks the sheet
        on its way to a write, so that is what the player hears first."""
        with service(self.ctx) as svc:
            check_current(svc.conn, self.inv.id, self.rev)

    def redraw(self) -> Tuple[discord.Embed, "EditorView"]:
        return render_panel(self.ctx, self.inv.id)


__all__ = ["BioModal", "ReviewBioModal", "EditorView", "render_panel", "CharacteristicsModal",
           "ResourcesModal", "SkillModal", "ask_before_roll", "refresh_panel", "show_stale"]
