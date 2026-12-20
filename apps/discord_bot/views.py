"""Discord UI components for investigator management.

All game/ownership logic lives in ``cocbot.characters.service``; these classes
only collect input, call the service with the *interacting* user's ID, and
render the result. Every component re-checks that the clicking user is the
owner, even though panels are sent ephemerally.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Dict, Iterator, Optional, Tuple

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import (CharacterError, InvestigatorService, StaleScreen, check_current, guild_scope,
                                       GLOBAL_SCOPE)
from cocbot.db.connection import get_conn, using_connection
from cocbot.db.repo_skill_defs import skill_display_names
from cocbot.i18n import render
from cocbot.mechanics import generation
from cocbot.mechanics.generation import ROLL_FORMULAS  # noqa: F401  (kept for importers)
from cocbot.ui.sheet_embed import build_list_embed, build_sheet_embed
from cocbot.ui.sheet_text import build_list_page, selection_summary

log = logging.getLogger(__name__)

PANEL_TIMEOUT = 15 * 60  # ephemeral interaction tokens live 15 minutes

# "Finish unchecked" (no occupation chosen) only certifies the characteristics: its message is
# cocbot.i18n "b16p1_finished_basic" (batch 16 P1-6: in the viewer's language).


@dataclass(frozen=True)
class Ctx:
    db_path: str
    owner_id: int
    guild_id: Optional[int]
    lang: str = "en"          # display language: 'en' | 'zh' | 'both'
    channel_id: Optional[int] = None   # a campaign channel: the editor points to /adjust there


@contextmanager
def service(ctx: Ctx, *, atomic: bool = False) -> Iterator[InvestigatorService]:
    from cocbot.pulp.one_tx import one_tx
    with get_conn(ctx.db_path) as conn, (one_tx(conn) if atomic else nullcontext(conn)) as tx:
        yield InvestigatorService(tx)


def campaign_context_for(svc: InvestigatorService, inv: Investigator, channel_id: Optional[int]):
    """The campaign context when ``inv`` is its owner's investigator in this channel's campaign."""
    from cocbot.campaigns.service import CampaignService
    cctx = CampaignService(svc.conn).context(inv.owner_user_id, channel_id)
    return cctx if cctx is not None and cctx.investigator.id == inv.id else None


def with_own_language(inv: Investigator) -> Investigator:
    """The investigator as its sheet lists it: an own language named but given no value is shown at its EDU base."""
    from cocbot.specializations import OWN_LANGUAGE
    edu = inv.characteristics.get("EDU")
    if not inv.own_language or OWN_LANGUAGE in inv.skills or edu is None:
        return inv
    import dataclasses
    return dataclasses.replace(inv, skills={**inv.skills, OWN_LANGUAGE: int(edu)})


def sheet_embed(svc: InvestigatorService, inv: Investigator, guild_id: Optional[int],
                channel_id: Optional[int] = None, lang: str = "en") -> discord.Embed:
    """The sheet; in a campaign channel the investigator plays in, with a note naming the campaign."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.ui.keeper_text import campaign_sheet_note
    cctx = campaign_context_for(svc, inv, channel_id)
    shown = with_own_language(cctx.investigator if cctx is not None else inv)
    from cocbot.campaigns.creation import hp_in_force      # closing sweep K, K-7: the hit points Finish writes
    shown = hp_in_force(svc.conn, shown)                    # fix run FXCLP, P-3: one reading with the PDF and Finish
    names = skill_display_names(svc.conn, shown.skills.keys())
    from cocbot.specializations import names_for         # a specialization: the family in the viewer's language
    names.update(names_for(svc.conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(svc.conn, inv.id, names, lang)       # lane B3: ticked skills marked in the list
    active = svc.active(inv.owner_user_id, guild_id)
    from cocbot.ui.creation_text import occupation_title           # sweep P: the occupation whose rules were checked
    embed = build_sheet_embed(shown, names, active_here=bool(active and active.id == inv.id), lang=lang,
                              occupation=occupation_title(svc.conn, shown, lang))
    if ticks is not None:
        embed.add_field(name=ticks[0], value=ticks[1], inline=False)
    notes = creation_notes_field(svc.conn, shown, lang)      # stored when creation was finished from Review
    if notes is not None:
        embed.add_field(name=notes[0], value=notes[1], inline=False)
    made_for = made_for_field(svc.conn, inv, lang)          # lane Ha: in any channel, draft or finished
    if made_for is not None:
        embed.add_field(name=made_for[0], value=made_for[1], inline=False)
    if inv.imported_sheet:                                  # batch 16, lane I: a draft made from an imported sheet
        from cocbot.export.sheet_import import sheet_field
        imported = sheet_field(svc.conn, inv, lang)
        if imported is not None:
            embed.add_field(name=imported[0], value=imported[1], inline=False)
    if cctx is not None:
        conditions = CampaignService(svc.conn).conditions(cctx.campaign.id, inv.id)
        names = ({c: ", ".join(x.shown(c) for x in conditions) for c in ("en", "zh")} if lang == "both" and conditions
                 else [x.shown(lang) for x in conditions])      # the bot's conditions in the reader's language
        title, text = campaign_sheet_note(cctx.campaign.name, names, lang)
        from cocbot.campaigns.sanity_day import day_line     # lane S2: Sanity lost today, for the player too
        text = f"{text}\n{day_line(svc.conn, cctx.campaign.id, inv.id, lang)}"[:1024]
        embed.add_field(name=title, value=text, inline=False)
        from cocbot.pulp.states import keys_of, mark_sheet      # lane S1, H4: the states beside HP
        mark_sheet(embed, keys_of(conditions), lang)
    else:                                                   # batch 14, lane M: marks carried, read only
        from cocbot.campaigns.carried import sheet_line
        carried = sheet_line(svc.conn, inv.id, lang)
        if carried is not None:
            embed.add_field(name=carried[0], value=carried[1], inline=False)
    from apps.discord_bot.sheet_rest_views import add_main_parts      # lane B1: money, weapons, fellows, portrait
    return add_main_parts(svc.conn, embed, shown, lang)


def mark_ticks(conn, investigator_id: int, names: Dict[str, str], lang: str) -> Optional[Tuple[str, str]]:
    """Lane B3: the investigator's ticked skills marked 📈 in ``names`` (the skills list), and the "Improvement ticks"
    field naming every ticked skill with its value now (a skill at its base is not in the list); None: no ticks. The
    player's sheet and the Keeper's draw it the same way."""
    from apps.discord_bot.improvement_views import skill_name
    from cocbot.i18n import label, render
    from cocbot.rolls.improvement import ticked
    ticks = ticked(conn, investigator_id)
    if not ticks:
        return None
    for key in ticks:
        if key in names:
            names[key] = f"{names[key]} 📈"
    listed = ", ".join(f"{skill_name(conn, k, lang)} {v}" for k, v in ticks.items())
    return label("b3_sheet_ticks_title", lang, 256), render("b3_sheet_ticks", lang, n=len(ticks), list=listed)[:1024]


def low_hp_line(conn, inv: Investigator, lang: str) -> Optional[str]:
    """Closing sweep K, K-7: for a Pulp draft made for a Pulp campaign, the hit points that campaign's rule gives it at
    Finish (said when the rule is low-pulp hit points, or when it overrides the draft's own low-pulp switch); None
    otherwise."""
    from cocbot.campaigns.creation import hp_in_force, low_hp_in_force
    from cocbot.i18n import render
    forced = low_hp_in_force(conn, inv)
    if forced is None or (not forced and not inv.low_pulp_hp):
        return None
    hp = hp_in_force(conn, inv).derived().hp_max
    return render("cs_k_made_for_low_hp" if forced else "cs_k_made_for_full_hp", lang, hp="—" if hp is None else hp)


def made_for_field(conn, inv: Investigator, lang: str) -> Optional[Tuple[str, str]]:
    """lane Ha: the campaign the investigator was made for (a draft: with the cap in force); None: no campaign."""
    from cocbot.campaigns.creation import creation_rules
    from cocbot.i18n import label, render
    from cocbot.ui.keeper_text import skill_cap_msg
    cr = creation_rules(conn, inv)
    if cr.campaign is None:
        return None
    if inv.status == STATUS_DRAFT:
        value = render("ha_sheet_value_draft", lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))
        hp = low_hp_line(conn, inv, lang)            # closing sweep K, K-7: why the sheet shows these hit points
        if hp:
            value += " · " + hp
    else:
        value = render("ha_sheet_value", lang, campaign=cr.campaign.name)
    return label("ha_sheet_title", lang, 256), value[:1024]


def creation_notes_field(conn, inv: Investigator, lang: str) -> Optional[Tuple[str, str]]:
    """The "Keeper notes (from creation)" field in the viewer's language, or None when there are none."""
    from cocbot.i18n import Msg, decode_msgs, label, localized_names
    from cocbot.ui.creation_text import creation_notes_text
    notes = decode_msgs(inv.creation_notes)
    from cocbot import specializations as specs          # fx13p: read now, from the sheet as it is
    live = [Msg("fx13p_own_dup", name=specs.display_names(conn, fam, label), own=inv.own_language)
            for key, fam, label, *_ in specs.carried(conn, specs.own_language_twins(conn, inv, list(inv.skills)))]
    if not notes and not live:
        return None
    title, text = creation_notes_text([*live, *notes], lang, localized_names(conn))
    return (label("fx13p_notes_title", lang, 256) if live else title), text


def render_panel(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "EditorView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        embed = sheet_embed(svc, inv, ctx.guild_id, ctx.channel_id, ctx.lang)
        in_campaign = campaign_context_for(svc, inv, ctx.channel_id) is not None
    return embed, EditorView(ctx, inv, in_campaign=in_campaign)


def error_text(err: Exception, ctx: Optional[Ctx] = None) -> str:
    """User-facing text for an error, localized when it carries a Msg and the language is known."""
    from cocbot.i18n import Msg, localize, localized_names
    if not isinstance(err, CharacterError):
        return "⚠️ Something went wrong. Please try again."
    payload = err.args[0] if err.args else str(err)
    if isinstance(payload, Msg):
        from cocbot.ui.pulp_text import readable_rulesets
        readable = readable_rulesets(payload)          # ruleset codes shown as names (fix round FX3)
        if ctx is not None and ctx.lang != "en":
            with get_conn(ctx.db_path) as conn:
                return f"⚠️ {localize(readable, ctx.lang, localized_names(conn))}"
        if readable is not payload:
            return f"⚠️ {readable}"
    return f"⚠️ {err}"


async def reply_error(interaction: discord.Interaction, err: Exception, ctx: Optional[Ctx] = None) -> None:
    msg = error_text(err, ctx)
    if not isinstance(err, CharacterError):
        log.exception("Unhandled error in character UI", exc_info=err)
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


async def show_stale(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, redraw=None) -> None:
    """The one handler for a screen that was out of date (StaleScreen; docs/PULP.md "Out-of-date screens"):
    nothing was saved, the player is told so, and the current version of the same screen is drawn in its
    place (``redraw``, returning an embed and a view that carry the new revision). When that screen can no
    longer be drawn (a draft finished or switched elsewhere) the sheet editor is drawn instead."""
    from cocbot.i18n import render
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

def _text(label: str, default: Optional[object] = None, *, required: bool = False, max_length: int = 100,
          placeholder: Optional[str] = None, style: discord.TextStyle = discord.TextStyle.short) -> discord.ui.TextInput:
    return discord.ui.TextInput(
        label=label,
        default=None if default is None else str(default),
        required=required,
        max_length=max_length,
        placeholder=placeholder,
        style=style,
    )


class OwnedModal(announcer.Modal):
    def __init__(self, ctx: Ctx, title: str, investigator_id: Optional[int] = None, from_panel: bool = True,
                 rev: Optional[int] = None):
        super().__init__(title=title, timeout=PANEL_TIMEOUT)
        self.ctx = ctx
        self.investigator_id = investigator_id
        self.from_panel = from_panel
        self.rev = rev            # the revision of the values the form was filled with when it opened

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.owner_id

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_panel(self.ctx, self.investigator_id)    # type: ignore[arg-type]

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.investigator_id, self.redraw)
            return
        await reply_error(interaction, error, self.ctx)

    async def apply(self, svc: InvestigatorService) -> Investigator:  # pragma: no cover - overridden
        raise NotImplementedError

    def compare_first(self) -> None:
        """StaleScreen when the screen this form was opened from is out of date (check_current): before what was
        typed is judged, so that is what the player hears first (Z2). A form with no revision compares nothing."""
        if self.investigator_id is not None:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.investigator_id, self.rev)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.keeper_sheet import follow_lines
        self.compare_first()
        question = hasattr(self, "question_id")
        try:
            with (self.answering(interaction, "save") if question else nullcontext()), \
                    service(self.ctx, atomic=self.from_panel and not question) as svc:
                inv = await self.apply(svc)
                if self.from_panel:
                    # Render against the same transaction, including a Bio edit without a question.
                    with using_connection(self.ctx.db_path, svc.conn):
                        embed, view = render_panel(self.ctx, inv.id)
                    notice = None
                    if inv.status == "ready":
                        follow = follow_lines(svc.conn, svc.sheet_follow, inv.name, self.ctx.lang)
                        notice = "\n".join([render("kp_applied", self.ctx.lang), *follow])
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        if self.from_panel:
            try:
                await interaction.response.edit_message(content=notice, embed=embed, view=view)
            except discord.HTTPException:
                # The save is committed even if Discord has dropped the original panel.
                send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
                try:
                    await send(content=notice, embed=embed, view=view, ephemeral=True)
                except discord.HTTPException:
                    log.warning("Saved investigator %s but could not refresh the editor", inv.id, exc_info=True)
        else:
            embed, view = self.created_screen(inv)
            await interaction.response.send_message(
                content=self.created_message(inv), embed=embed, view=view, ephemeral=True
            )

    def created_message(self, inv: Investigator) -> Optional[str]:
        return None

    def created_screen(self, inv: Investigator) -> Tuple[discord.Embed, discord.ui.View]:
        return render_panel(self.ctx, inv.id)


class BioModal(OwnedModal):
    """Create a new investigator (investigator_id=None) or edit biography."""

    def __init__(self, ctx: Ctx, inv: Optional[Investigator] = None, from_panel: bool = True,
                 ruleset: Optional[str] = None, campaign_id: Optional[int] = None, campaign_choices: int = 0,
                 campaign_name: Optional[str] = None, ruleset_asked: Optional[str] = None):
        from cocbot.i18n import label as _label45        # batch 16 P1-6: the title in the viewer's language
        super().__init__(ctx, _label45("b16p1_new_inv_title", ctx.lang, 45) if inv is None
                         else _label45("b16p1_bio_title", ctx.lang, 45, name=inv.name),
                         None if inv is None else inv.id, from_panel, None if inv is None else inv.rev)
        self.ruleset = ruleset      # new investigators only; None = default_ruleset()
        # lane Ha, new investigators only: the campaign /character create decided, and how many it could choose from
        self.campaign_id, self.campaign_choices = campaign_id, campaign_choices
        self.campaign_name, self.campaign_gone = campaign_name, False      # lane Ha2: closed before the form came back
        self.ruleset_asked = ruleset_asked      # lane Hr: the ruleset option the campaign's replaced (None: none)
        self.name_input = _text("Name", inv.name if inv else None, required=True, max_length=64)
        self.occupation_input = _text("Occupation", inv.occupation if inv else None, placeholder="e.g. Antiquarian")
        self.age_input = _text("Age", inv.age if inv else None, max_length=3, placeholder="15-89 is typical")
        self.residence_input = _text("Residence", inv.residence if inv else None)
        self.birthplace_input = _text("Birthplace", inv.birthplace if inv else None)
        for item in (self.name_input, self.occupation_input, self.age_input, self.residence_input, self.birthplace_input):
            self.add_item(item)

    def bio_values(self) -> dict:
        """lane AG: what the form saves on an existing investigator (the Age step's question repeats it)."""
        return dict(name=self.name_input.value, occupation=self.occupation_input.value, age=self.age_input.value,
                    residence=self.residence_input.value, birthplace=self.birthplace_input.value)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if self.investigator_id is not None:      # lane AG: an age change that undoes an applied band asks first
            self.compare_first()
            from apps.discord_bot.age_views import asks_first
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
            # lane Ha2: gone or archived since the command: the service made it for no campaign (Ha3: its rule)
            self.campaign_gone = self.campaign_id is not None and inv.creation_campaign_id is None
            # First investigator in this context becomes active automatically.
            if svc.active(self.ctx.owner_id, self.ctx.guild_id) is None:
                svc.select(self.ctx.owner_id, inv.id, self.ctx.guild_id)
            return inv
        return svc.update_bio(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev,
                              name=self.name_input.value, **bio)

    def created_message(self, inv: Investigator) -> Optional[str]:
        from cocbot.i18n import render
        from apps.discord_bot.pulp_creation_views import rules_name
        rules = render("pc_created_rules", self.ctx.lang, rules=rules_name(inv.ruleset, self.ctx.lang))
        from apps.discord_bot.campaign_choice_views import created_campaign_line, created_override_line
        if self.campaign_gone:          # lane Ha2
            line = render("ha_created_gone", self.ctx.lang, campaign=self.campaign_name or "?")
        else:
            line = created_campaign_line(self.ctx, inv, self.campaign_choices)      # lane Ha
        if line:
            rules += "\n" + line
        if self.ruleset_asked:          # lane Hr
            rules += "\n" + created_override_line(self.ctx.lang, inv, self.ruleset_asked, self.campaign_name or "?",
                                                   self.campaign_gone)
        if inv.is_pulp:
            from apps.discord_bot.pulp_creation_views import knacks_text
            from cocbot.campaigns.creation import talents_in_force
            with get_conn(self.ctx.db_path) as conn:      # lane Ha2: the number of talents THIS draft takes
                knacks = knacks_text(talents_in_force(conn, inv), self.ctx.lang)
            return render("pc_created_pulp", self.ctx.lang, name=inv.name, knacks=knacks) + "\n" + rules
        return render("b16p1_created_draft", self.ctx.lang, name=inv.name) + "\n" + rules    # batch 16 P1-6

    def created_screen(self, inv: Investigator) -> Tuple[discord.Embed, discord.ui.View]:
        """A new Pulp hero opens on the first creation step, the archetype (docs/PULP.md 1.1); a standard
        7e investigator's first step, the characteristics, is on the sheet editor."""
        if inv.is_pulp:
            from apps.discord_bot.creation_views import render_step
            return render_step(self.ctx, inv.id, "archetype")
        return render_panel(self.ctx, inv.id)


class CharacteristicsModal(Question, OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator, keys: Tuple[str, ...]):
        super().__init__(ctx, f"Characteristics — {inv.name}"[:45], inv.id, rev=inv.rev)
        self.inputs = {}
        formulas = generation.formulas(inv.ruleset, inv.core_characteristic if inv.is_pulp else None)
        for key in keys:
            current = inv.luck if key == "LUCK" else inv.characteristics.get(key)
            if inv.is_pulp:      # Pulp dice and the quick-fire hint (docs/PULP.md 1.3, 1.5, 1.18)
                from apps.discord_bot.pulp_creation_views import characteristic_input
                label, placeholder = characteristic_input(inv, key, ctx.lang)
            else:
                label = f"{'Luck' if key == 'LUCK' else key} (RAW roll: {formulas[key]})"
                placeholder = generation.characteristic_range(inv, key)     # fix FX16N, N-1: 0-200 for POW, SIZ
            ti = _text(label, current, max_length=3, placeholder=placeholder)
            self.inputs[key] = ti
            self.add_item(ti)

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
        super().__init__(ctx, f"Skill — {inv.name}"[:45], inv.id, rev=inv.rev)
        from cocbot.i18n import label
        self.skill_input = _text(label("picker_search_label", ctx.lang, 45), required=True, max_length=60,
                                 placeholder=label("picker_search_example", ctx.lang, 100))
        self.value_input = _text("Value (blank = untrained, use base)", max_length=3, placeholder="0-200")
        self.base_input = _text(label("b2_base_label", ctx.lang, 45), max_length=2,
                                placeholder=label("b2_base_form_ph", ctx.lang, 100))
        self.add_item(self.skill_input)
        self.add_item(self.value_input)
        self.add_item(self.base_input)
        self.ask(ctx.db_path, "sheet.skill", "opener", user=ctx.owner_id, investigator=inv.id,
                 channel=ctx.channel_id, data=dict(rev=inv.rev, guild=ctx.guild_id))

    async def apply(self, svc: InvestigatorService) -> Investigator:
        return svc.set_skill(self.ctx.owner_id, self.investigator_id, self.skill_input.value, self.value_input.value,
                             expect_rev=self.rev, base=self.base_input.value or None)


class ResourcesModal(Question, OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, f"Current values — {inv.name}"[:45], inv.id, rev=inv.rev)
        d = inv.derived()
        hp_label = f"HP (max {d.hp_max}; blank = full)" if d.hp_max is not None else "HP (set CON and SIZ first)"
        mp_label = f"MP (max {d.mp_max}; blank = full)" if d.mp_max is not None else "MP (set POW first)"
        self.hp_input = _text(hp_label, inv.hp_current, max_length=3)
        self.mp_input = _text(mp_label, inv.mp_current, max_length=3)
        # closing sweep P, P-4: a draft's blank SAN keeps following starting Sanity; a finished one's blank is POW now
        # (less an experience package's Sanity), as the writer restores it
        from cocbot.characters.models import STATUS_DRAFT
        from cocbot.i18n import label as _label
        if inv.status == STATUS_DRAFT or d.san_start is None:
            san_label = _label("cs_p_san_blank_draft", ctx.lang, 45, max=d.san_max)
        else:
            san_label = _label("cs_p_san_blank_ready", ctx.lang, 45, max=d.san_max,
                               value=max(0, min(d.san_start - inv.experience_san, d.san_max)))
        self.san_input = _text(san_label, inv.san_current, max_length=3)
        self.luck_input = _text("Luck", inv.luck, required=True, max_length=3)
        for item in (self.hp_input, self.mp_input, self.san_input, self.luck_input):
            self.add_item(item)

        self.ask(ctx.db_path, "sheet.resources", "opener", user=ctx.owner_id, investigator=inv.id,
                 sets=dict(hp=inv.hp, mp=inv.mp, san=inv.san, luck=inv.luck),
                 channel=ctx.channel_id, data=dict(rev=inv.rev, guild=ctx.guild_id))

    async def apply(self, svc: InvestigatorService) -> Investigator:
        return svc.set_resources(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev, hp=self.hp_input.value,
                                 mp=self.mp_input.value, san=self.san_input.value, luck=self.luck_input.value)


# --- views --------------------------------------------------------------------

class OwnedView(announcer.View):
    def __init__(self, ctx: Ctx, timeout: float = PANEL_TIMEOUT):
        super().__init__(timeout=timeout)
        self.ctx = ctx
        self.rev: Optional[int] = None       # the investigator's revision this screen was drawn from

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.owner_id:
            from cocbot.i18n import render
            from cocbot.preferences import get_language      # in the reader's language, not the panel owner's
            with get_conn(self.ctx.db_path) as conn:
                lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            await interaction.response.send_message(render("panel_not_yours", lang), ephemeral=True)
            return False
        return True

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        """The current version of this screen (after StaleScreen). Screens override it; by default the
        sheet editor of the investigator is drawn (show_stale)."""
        raise CharacterError("no screen of its own to redraw")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:  # type: ignore[override]
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.investigator_id, self.redraw)
            return
        await reply_error(interaction, error, self.ctx)


class EditorView(Question, OwnedView):
    """The investigator sheet editor: one button per step of the sheet.

    Laid out for a phone (LAYOUT): row 0 is the creation path in order, row 1 typing values by hand,
    row 2 the rest. Labels stay within LABEL_MAX characters so a phone does not cut them off."""

    LABEL_MAX = 20
    LAYOUT = (
        ("archetype_button", "roll_button", "arrange_button", "talents_button", "creation_button"),
        ("bio_button", "chars1_button", "chars2_button", "skill_button", "resources_button"),
        # lane Ha: Campaign (drafts only) fits row 2: a draft shows Rules or Pulp options, never both, and Finish
        # stays last
        ("select_button", "rules_button", "pulp_options_button", "campaign_button", "archive_button", "finish_button"),
        ("story_button", "point_buy_button", "quick_fire_button"),   # lane B1; sweep P: drafts' other methods
    )

    def __init__(self, ctx: Ctx, inv: Investigator, confirm: Optional[str] = None, in_campaign: bool = False):
        super().__init__(ctx)
        self.inv = inv
        self.rev = inv.rev
        self.in_campaign = in_campaign
        self.playing = self._playing(ctx, inv)
        from cocbot.i18n import label as _label
        if in_campaign:
            # HP/MP/SAN/Luck of a participant are changed with /adjust in its campaign's channel (lane Rs1)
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
            from apps.discord_bot.questions import Decision
            Decision(self.finish_button).ask(ctx.db_path, "sheet.finish", "opener", user=ctx.owner_id,
                investigator=inv.id, channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev,
                confirm=confirm, in_campaign=in_campaign))
        if self.roll_button in self.children:
            from apps.discord_bot.questions import Decision
            Decision(self.roll_button).ask(ctx.db_path, "sheet.roll", "opener", user=ctx.owner_id, investigator=inv.id,
                                           channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev,
                                           confirm=confirm, in_campaign=in_campaign))
        self._lay_out()
        if not draft and not inv.believer:
            self.belief_button = discord.ui.Button(label=_label("fx17c3_choose", ctx.lang, 80), row=3)
            self.belief_button.callback = self._belief
            self.add_item(self.belief_button)

    async def _belief(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.belief_views import choose
        await choose(interaction, self.ctx, self.inv.id)

    @staticmethod
    def _playing(ctx: Ctx, inv: Investigator) -> Optional[str]:
        """The active campaign the hero plays in (its HP, MP, SAN and Luck change only there), or None."""
        from cocbot.characters.service import playing_campaign
        with get_conn(ctx.db_path) as conn:
            return playing_campaign(conn, inv.id)

    @staticmethod
    def _campaign_control(ctx: Ctx, inv: Investigator) -> bool:
        from apps.discord_bot.campaign_choice_views import campaign_control_shown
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
        from cocbot.i18n import label as _label
        from cocbot.mechanics import arrangement
        self.arrange_button.label = _label("arr_btn", ctx.lang, self.LABEL_MAX)
        self.finish_button.label = _label("btn_finish_unchecked", ctx.lang, self.LABEL_MAX)
        self.story_button.label = _label("b1_btn_story", ctx.lang, self.LABEL_MAX)
        self.point_buy_button.label = _label("sw_p_btn_point_buy", ctx.lang, self.LABEL_MAX)     # sweep P
        self.quick_fire_button.label = _label("sw_p_btn_quick_fire", ctx.lang, self.LABEL_MAX)
        if not draft or inv.is_pulp:
            self.remove_item(self.point_buy_button)       # the Pulp book gives no point buy (cocbot.mechanics.methods)
        if not draft:
            self.remove_item(self.quick_fire_button)
        if not draft or arrangement.live_rolls(inv) is None:
            self.remove_item(self.arrange_button)     # nothing the bot rolled is on the sheet to rearrange
        self.campaign_button.label = _label("ha_btn_campaign", ctx.lang, self.LABEL_MAX)
        if not draft or not self._campaign_control(ctx, inv):     # lane Ha2: no campaign to choose, none held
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
        if confirm == "finish":          # finishing as a basic sheet, either ruleset (FX15, F11)
            from cocbot.i18n import label
            self.finish_button.label = label("pc_btn_finish_basic_confirm", ctx.lang, self.LABEL_MAX)
            self.finish_button.style = discord.ButtonStyle.danger
        if inv.is_complete is False:
            self.finish_button.disabled = True
        self._ruleset_buttons(inv, draft)

    def _ruleset_buttons(self, inv: Investigator, draft: bool) -> None:
        """A standard 7e draft gets only the ruleset switch; a Pulp hero gets Archetype and Talents
        (drafts, on the creation row) and the Pulp options panel (docs/PULP.md 1.2, 1.8, 1.19)."""
        from cocbot.i18n import label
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
        self._compare_first()               # it reads the sheet to decide whether to roll now (X2)
        inv = self._fresh()
        has_values = any(v is not None for v in inv.characteristics.values()) or inv.luck is not None
        no_core = inv.is_pulp and not inv.core_characteristic      # docs/PULP.md 1.3: the archetype picks it
        if (has_values or no_core) and self.confirm != "roll":
            embed, _ = render_panel(self.ctx, inv.id)
            view = EditorView(self.ctx, inv, confirm="roll", in_campaign=self._in_campaign())
            from cocbot.i18n import render as _render
            content = _render("b16p1_roll_replaces", self.ctx.lang)                  # batch 16 P1-6
            if no_core:
                from cocbot.i18n import label, render
                content = render("pc_roll_no_arch", self.ctx.lang, formula=generation.CORE_FORMULA)
                if has_values:
                    content += "\n" + render("pc_roll_overwrite", self.ctx.lang)
                view.roll_button.label = label("pc_btn_roll_anyway", self.ctx.lang, EditorView.LABEL_MAX)
            await interaction.response.edit_message(content=content, embed=embed, view=view)
            return
        with button.question.answering(interaction, "roll"), service(self.ctx) as svc:
            inv = svc.roll_characteristics(self.ctx.owner_id, inv.id, expect_rev=self.rev)
        if inv.is_pulp:
            from apps.discord_bot.pulp_creation_views import rolled_text
            await refresh_panel(interaction, self.ctx, inv.id, content=rolled_text(inv, self.ctx.lang))
            return
        from cocbot.i18n import render
        await refresh_panel(interaction, self.ctx, inv.id,
                            content=render("b16p1_rolled_standard", self.ctx.lang) + "\n" + render("arr_hint", self.ctx.lang))

    @discord.ui.button(label="Point buy", style=discord.ButtonStyle.secondary, emoji="🧮", row=3)
    async def point_buy_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.char_methods import MethodModal       # sweep P
        await interaction.response.send_modal(MethodModal(self.ctx, self._fresh(), "point_buy"))

    @discord.ui.button(label="Quick fire", style=discord.ButtonStyle.secondary, emoji="⚡", row=3)
    async def quick_fire_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.char_methods import MethodModal       # sweep P
        await interaction.response.send_modal(MethodModal(self.ctx, self._fresh(), "quick_fire"))

    @discord.ui.button(label="Rearrange", style=discord.ButtonStyle.secondary, emoji="🔀", row=0)
    async def arrange_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.arrange_views import show_arrange
        await show_arrange(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Skill", style=discord.ButtonStyle.primary, emoji="📚", row=1)
    async def skill_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SkillModal(self.ctx, self._fresh()))

    @discord.ui.button(label="HP·MP·SAN", style=discord.ButtonStyle.secondary, emoji="❤️", row=1)
    async def resources_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self._in_campaign() or self._playing(self.ctx, self.inv):
            # changed with /adjust in the campaign's channel now (Z5): this editor was drawn before the hero joined
            self._compare_first()
            await refresh_panel(interaction, self.ctx, self.inv.id)
            return
        await interaction.response.send_modal(ResourcesModal(self.ctx, self._fresh()))

    @discord.ui.button(label="Story & gear", style=discord.ButtonStyle.secondary, emoji="📖", row=3)
    async def story_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.sheet_rest_views import open_story
        await open_story(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Make active", style=discord.ButtonStyle.success, emoji="⭐", row=2)
    async def select_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with service(self.ctx) as svc:
            inv = svc.select(self.ctx.owner_id, self.inv.id, self.ctx.guild_id, expect_rev=self.rev)
        where = ("in this server (overrides your default here)" if self.ctx.guild_id
                 else "as your default everywhere (servers with their own choice keep it)")
        await refresh_panel(interaction, self.ctx, inv.id, content=f"⭐ **{inv.name}** is now active {where}.")

    @discord.ui.button(label="Occupation & skills", style=discord.ButtonStyle.primary, emoji="🧭", row=0)
    async def creation_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Finish unchecked", style=discord.ButtonStyle.success, emoji="✅", row=2)
    async def finish_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.inv.occupation_id:
            from apps.discord_bot.creation_views import open_creation
            await open_creation(interaction, self.ctx, self.inv.id, "review")
            return
        if self.confirm == "finish":
            self._compare_first()           # the second press finishes; it reads the sheet first (X2)
        fresh = self._fresh()
        if self.confirm != "finish":
            # Both rulesets confirm first (fix round F11): a basic sheet skips the creation checks; say
            # which (Pulp: fix round FX15), and how to get them.
            from cocbot.i18n import render
            embed, _ = render_panel(self.ctx, fresh.id)
            view = EditorView(self.ctx, fresh, confirm="finish", in_campaign=self._in_campaign())
            if fresh.is_pulp:
                from cocbot.pulp import data
                requirements = ", ".join(f"{arch.name} → {data.talent(key).name}"
                                         for arch in data.archetypes().values() for key in arch.required_talents)
                content = render("pc_basic_finish_warning", self.ctx.lang, requirements=requirements)
            else:
                content = render("basic_finish_warning", self.ctx.lang)
            if fresh.imported_sheet:          # batch 16, lane I: the warnings it finishes with, by their number
                from cocbot.export.sheet_import import finish_warnings, kind_label, warning_lines
                from cocbot.i18n import localize
                with service(self.ctx) as svc:
                    n = len(finish_warnings(svc.conn, fresh))
                    lines = warning_lines(svc.conn, fresh, "en" if self.ctx.lang == "both" else self.ctx.lang, 1200)
                content = "\n".join([render("b16i_editor_finish", self.ctx.lang, n=n,     # FX15I, I-8: the list too
                                            kind={c: localize(kind_label(fresh), c) for c in ("en", "zh")}),
                                     *lines, content])
            if fresh.experience_package:          # lane X: the package's age is checked at Finish
                from cocbot.characters import experience
                from cocbot.i18n import localize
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
            from apps.discord_bot.creation_views import CREATION_FINISHED_MESSAGE, creation_finished_text
            from cocbot.i18n import render as _render                 # batch 16 P1-6: in the viewer's language
            message = (creation_finished_text(inv.name, self.ctx.lang, True) if inv.is_pulp
                       else _render("ag_creation_finished", self.ctx.lang, name=inv.name))
        else:
            from cocbot.i18n import render as _render
            message = _render("b16p1_finished_basic", self.ctx.lang, name=inv.name)
        if inv.is_pulp and not inv.creation_validated:
            from cocbot.i18n import render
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
        from apps.discord_bot.pulp_creation_views import show_ruleset
        await show_ruleset(interaction, self.ctx, self.inv.id)

    @discord.ui.button(label="Archetype", style=discord.ButtonStyle.primary, emoji="🦸", row=0)
    async def archetype_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id, "archetype")

    @discord.ui.button(label="Talents", style=discord.ButtonStyle.primary, emoji="✨", row=0)
    async def talents_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.creation_views import open_creation
        await open_creation(interaction, self.ctx, self.inv.id, "talents")

    @discord.ui.button(label="Pulp options", style=discord.ButtonStyle.secondary, emoji="⚙️", row=2)
    async def pulp_options_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.pulp_creation_views import show_options
        await show_options(interaction, self.ctx, self.inv.id)     # in a campaign or not: read there (Z5)

    # row 3 while every button is first added (six would not fit row 2); _lay_out moves it to row 2 (LAYOUT)
    @discord.ui.button(label="Campaign", style=discord.ButtonStyle.secondary, emoji="🎯", row=3)
    async def campaign_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from apps.discord_bot.campaign_choice_views import show_campaign_choice     # lane Ha
        await show_campaign_choice(interaction, self.ctx, self.inv.id, "editor")

    def _fresh(self) -> Investigator:
        with service(self.ctx) as svc:
            return svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)

    def _in_campaign(self) -> bool:
        """Whether the hero plays in this channel's campaign now, read from storage: a screen this editor draws
        again or opens shows what the current sheet allows, not what this one did when it was drawn (Z5)."""
        with service(self.ctx) as svc:
            return campaign_context_for(svc, svc.get(self.ctx.owner_id, self.inv.id), self.ctx.channel_id) is not None

    def _compare_first(self) -> None:
        """StaleScreen when this editor is out of date (check_current): before a callback that checks the sheet
        on its way to a write, so that is what the player hears first."""
        with service(self.ctx) as svc:
            check_current(svc.conn, self.inv.id, self.rev)

    def redraw(self) -> Tuple[discord.Embed, "EditorView"]:
        return render_panel(self.ctx, self.inv.id)


def render_collection(ctx: Ctx, show_archived: bool = False, page: int = 0) -> Tuple[discord.Embed, "CollectionView"]:
    """`/character list` page: who is active here and why, plus a bounded page of investigators."""
    from dataclasses import replace
    from cocbot.ui.creation_text import occupation_title
    with service(ctx) as svc:
        all_invs = svc.list(ctx.owner_id, include_archived=True)
        all_invs = [replace(i, occupation=occupation_title(svc.conn, i, ctx.lang))
                    if i.occupation_id and (show_archived or not i.is_archived) else i for i in all_invs]
        active = svc.active(ctx.owner_id, ctx.guild_id)
        sel = svc.selections(ctx.owner_id, ctx.guild_id)
    shown = all_invs if show_archived else [i for i in all_invs if not i.is_archived]
    hidden = 0 if show_archived else sum(1 for i in all_invs if i.is_archived)
    summary = selection_summary(sel.get("server"), sel.get("default"), in_guild=ctx.guild_id is not None)
    list_page = build_list_page(shown, active.id if active else None, page, summary)
    live = [i for i in all_invs if not i.is_archived]  # at most MAX_LIVE_INVESTIGATORS (25)
    view = CollectionView(ctx, live, show_archived, list_page.page, list_page.pages)
    return build_list_embed(list_page, hidden), view


class CollectionView(OwnedView):
    """`/character list`: page buttons plus a select menu that opens an editor."""

    def __init__(self, ctx: Ctx, live: list, show_archived: bool = False, page: int = 0, pages: int = 1):
        super().__init__(ctx)
        self.show_archived = show_archived
        self.page = page
        options = [
            discord.SelectOption(
                label=inv.name[:100],
                value=str(inv.id),
                description=(f"{inv.occupation or 'No occupation'} · {inv.status}")[:100],
            )
            for inv in live[:25]
        ]
        if options:
            select = discord.ui.Select(placeholder="Open an investigator…", options=options, row=0)
            select.callback = self._on_select  # type: ignore[assignment]
            self.select = select
            self.add_item(select)
        if pages > 1:
            prev_b = discord.ui.Button(label="◀ Previous", style=discord.ButtonStyle.secondary,
                                       disabled=page <= 0, row=1)
            next_b = discord.ui.Button(label="Next ▶", style=discord.ButtonStyle.secondary,
                                       disabled=page >= pages - 1, row=1)
            prev_b.callback = self._prev  # type: ignore[assignment]
            next_b.callback = self._next  # type: ignore[assignment]
            self.add_item(prev_b)
            self.add_item(next_b)

    async def _go(self, interaction: discord.Interaction, page: int) -> None:
        embed, view = render_collection(self.ctx, self.show_archived, page)
        await interaction.response.edit_message(embed=embed, view=view)

    async def _prev(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page - 1)

    async def _next(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page + 1)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        investigator_id = int(self.select.values[0])
        try:
            embed, view = render_panel(self.ctx, investigator_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.edit_message(content=None, embed=embed, view=view)


def delete_warning(name: str, lang: str = "en") -> str:
    """What the permanent deletion's confirmation says: whom it deletes, and that it cannot be undone."""
    from cocbot.i18n import render
    return render("delete_confirm", lang, name=name)


def render_delete(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "ConfirmDeleteView"]:
    """The permanent deletion's confirmation as it is now: the investigator's current name and the warning,
    with its buttons (the redraw after an out-of-date press). Refused when it is no longer archived."""
    from cocbot.characters.service import InvalidState
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
    if not inv.is_archived:
        raise InvalidState("Only archived investigators can be deleted. Archive it first.")
    embed = discord.Embed(title=inv.name[:256], description=delete_warning(inv.name, ctx.lang)[:4096],
                          color=discord.Color.dark_red())
    return embed, ConfirmDeleteView(ctx, inv)


class ConfirmDeleteView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, timeout=120)
        self.inv = inv
        self.rev = inv.rev

    def redraw(self) -> Tuple[discord.Embed, "ConfirmDeleteView"]:
        return render_delete(self.ctx, self.inv.id)

    @discord.ui.button(label="Delete permanently", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with service(self.ctx) as svc:
            svc.delete(self.ctx.owner_id, self.inv.id, expect_rev=self.rev)
        await interaction.response.edit_message(content=f"🗑️ **{self.inv.name}** was deleted.", view=None)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Cancelled.", view=None)
        self.stop()


# --- after Finish (lane Un-b) -------------------------------------------------------------------------

def finish_copy_line(inv: Investigator, saved: object, lang: str) -> str:
    """The Finish message's line about the as-created copy (``InvestigatorService.finish_copy``): saved, how to
    get it back, or that it could not be saved; empty when Finish made none."""
    from cocbot.i18n import render
    if saved is False:
        return "\n" + render("un_copy_failed", lang, name=inv.name)
    if isinstance(saved, Investigator):
        return "\n" + render("un_copy_saved", lang, name=inv.name, copy=saved.name)
    return ""


def join_offers(conn, user_id: object, channel_id: Optional[object], inv: Investigator) -> list:
    """The campaigns the Finish message offers to join: in a channel of an active campaign whose Keeper (or
    assistant) the player is not, with an investigator in no campaign: that campaign, then the one the draft
    was made for when it is another active one the player does not run. Elsewhere: none."""
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    from cocbot.characters.service import playing_campaign
    svc = CampaignService(conn)
    here = svc.campaign_for_channel(channel_id)
    if here is None or playing_campaign(conn, inv.id) is not None:
        return []
    found = [here]
    made_for = svc._campaign(inv.creation_campaign_id) if inv.creation_campaign_id else None
    if made_for is not None and made_for.status == "active" and made_for.id != here.id:
        found.append(made_for)
    return [c for c in found if svc.role_of(c.id, user_id) not in KEEPER_ROLES]


class JoinOfferView(Question, OwnedView):
    """One "Join <campaign>" button per offered campaign: what ``/campaign join`` does with this investigator."""

    def __init__(self, ctx: Ctx, investigator_id: int, campaigns: list):
        super().__init__(ctx)
        from cocbot.i18n import label
        self.investigator_id = investigator_id
        for camp in campaigns:
            b = discord.ui.Button(label=label("un_btn_join", ctx.lang, 80, campaign=camp.name),
                                  style=discord.ButtonStyle.primary, emoji="🎲")
            from apps.discord_bot.questions import Decision
            question = Decision(b).ask(ctx.db_path, "join.offer", "opener", user=ctx.owner_id, investigator=investigator_id,
                                       channel=ctx.channel_id, data=dict(campaign=camp.id, guild=ctx.guild_id))
            b.callback = self._joiner(camp.id, question)  # type: ignore[assignment]
            self.add_item(b)

    def _joiner(self, campaign_id: int, question):
        async def join(interaction: discord.Interaction) -> None:
            from apps.discord_bot.campaign_cog import join_action
            from apps.discord_bot.keeper_views import announce
            try:
                with question.answering(interaction, campaign_id) as conn:
                    text, post = join_action(conn, self.ctx.owner_id, campaign_id, self.investigator_id,
                                             self.ctx.lang)
            except CharacterError as e:
                await reply_error(interaction, e, self.ctx)
                return
            await interaction.response.edit_message(content=text, view=None)
            self.stop()
            await announce(interaction, self.ctx.db_path, campaign_id, post, self.ctx.lang)     # lane Un-c
        return join


async def offer_join(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    """After Finish has answered: in a campaign's channel, a follow-up offering to join it (join_offers)."""
    from cocbot.i18n import render
    with get_conn(ctx.db_path) as conn:
        inv = InvestigatorService(conn).get(ctx.owner_id, investigator_id)
        offers = join_offers(conn, ctx.owner_id, ctx.channel_id, inv)
    if offers:
        await interaction.followup.send(render("un_join_offer", ctx.lang, name=inv.name),
                                        view=JoinOfferView(ctx, inv.id, offers), ephemeral=True)


def scope_label(scope: str) -> str:
    if scope == GLOBAL_SCOPE:
        return "as your default everywhere (servers where you chose someone else keep that choice)"
    if scope.startswith("guild:"):
        return "in this server (overrides your default here)"
    return scope


__all__ = [
    "Ctx", "BioModal", "EditorView", "CollectionView", "ConfirmDeleteView", "render_collection",
    "render_panel", "reply_error", "service", "sheet_embed", "guild_scope", "scope_label",
]
