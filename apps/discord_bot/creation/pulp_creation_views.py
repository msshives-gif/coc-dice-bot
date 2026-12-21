"""Discord UI for Pulp Cthulhu heroes (docs/PULP.md section 1).

Screens: the archetype and talent creation steps, the archetype-point screen inside the skill-point
step, the step navigation for Pulp heroes, the "Pulp options" panel (low-pulp hit points) and the
ruleset switch with its confirmation. Presentation only: every rule and number comes from
cocbot.pulp (data, rules, service), cocbot.occupations.service, cocbot.characters.service and
cocbot.mechanics.generation. Text follows the player's display language (Ctx.lang).
"""
from __future__ import annotations

import random
from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.campaigns.campaign_context import campaign_context_for
from apps.discord_bot.posts import replies
from apps.discord_bot.posts.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.creation.creation_views import R, StepView, _base_embed, creation, needs_archetype
from apps.discord_bot.creation.point_forms import points_field_label, signed_in_set
from apps.discord_bot.posts.panels import Ctx, service, OwnedModal, OwnedView
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError, InvalidState, check_current
from cocbot.db import repo_investigators as repo
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render, skill_names
from cocbot.mechanics import generation
from cocbot.occupations.rules import MODE_SET, ArchetypeBatchResult
from cocbot.occupations.service import (
    ArchetypeRejected, archetype_skill_keys, load_archetype_points, load_points, skill_bases,
)
from cocbot.pulp import data as pulp_data
from cocbot.pulp import rules as pulp_rules
from cocbot.pulp.service import PulpService, random_talents
from cocbot.rulesets import COC7E, PULP
from cocbot.ui.creation_text import ALLOC_PAGE, archetype_result_text, parse_points
from cocbot.ui.pulp_text import data_lang, talent_display
from cocbot.ui.sheet_text import hp_rule_text
from apps.discord_bot.creation.creation_standing import each, joined      # parts said in each language once
from cocbot.campaigns.creation import (talents_in_force, talents_bound, creation_rules,
                                       low_hp_in_force,       # the campaign decides it, not this switch
                                       hp_in_force)       # one reading with the PDF and Finish
from cocbot import specializations as specs
from apps.discord_bot.posts.screen_tags import tag_form, tag

CONTENT_LIMIT = 2000           # Discord message content
FIELD_LIMIT = 1024             # embed field value
NAV_STEPS = ("archetype", "talents", "occupation", "choices", "allocation", "review")
NAV_CODES = {"archetype": "pc_nav_archetype", "talents": "pc_nav_talents", "occupation": "nav_occupation",
             "choices": "nav_choices", "allocation": "nav_allocation", "review": "nav_review"}


def make_rng() -> random.Random:
    """Dice for "Roll randomly" and "Re-roll the core characteristic" (tests replace this)."""
    return random.Random()


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def rules_name(ruleset: str, lang: str) -> str:
    return render("pc_rules_pulp" if ruleset == PULP else "pc_rules_coc7e", lang)


def creation_talents(conn, investigator_id: int) -> List[str]:
    """The hero's creation talents, in the order chosen."""
    return [k for k, kind, source, _ in repo.load_talents(conn, investigator_id)
            if kind == "pulp" and source == "creation"]


def talents_number(inv: Investigator, conn=None) -> int:
    """Talents this hero takes at creation: its own setting, 0-4 (docs/PULP.md 1.8, 1.20), or
    (given the connection) its campaign's number when that decides it (cocbot.campaigns.creation.talents_in_force)."""
    if conn is None:
        return int(inv.creation_talents)
    return talents_in_force(conn, inv)


def talent_rule_text(n: int, lang: str) -> str:
    """How many talents a draft takes, said in words that fit the number (0, 1, more)."""
    return render("ha_talent_rule_0" if n == 0 else "ha_talent_rule_1" if n == 1 else "pc_talent_rule", lang, n=n)


def knacks_text(n: int, lang: str) -> str:
    """The number of talents in the message after creating a Pulp hero (0-4: docs/PULP.md 1.20)."""
    return render(f"ha_knacks_{min(max(int(n), 0), 4)}", lang)


def pulp_next_step(svc, inv: Investigator) -> str:
    """Where a Pulp hero resumes, in the book's order (docs/PULP.md 1.1): archetype, characteristics,
    talents, then the occupation steps as for any investigator."""
    if needs_archetype(inv):
        return "archetype"
    if inv.missing_characteristics:
        return "characteristics"
    arch = pulp_data.archetype(inv.archetype_key)
    errors, _ = pulp_rules.talent_problems(creation_talents(svc.conn, inv.id), arch, talents_number(inv, svc.conn),
                                           talents_bound(svc.conn, inv))
    if errors:
        return "talents"
    return svc.next_step(inv)


def _skill_list(r: R, tokens: Sequence[str]) -> str:
    """An archetype's skills in the player's language; a group token reads as "Fighting (any)"."""
    out = []
    for tok in tokens:
        if tok.startswith("@"):
            out.append(r.t(f"pc_group_{pulp_data.GROUP_TOKENS[tok]}"))
        else:
            out.append(r.names.get(tok, tok))
    return ", ".join(out)


def _talent_names(keys: Sequence[str]) -> str:
    return ", ".join(pulp_data.talent(k).name if pulp_data.talent(k) else k for k in keys)


# --- step navigation for Pulp heroes -------------------------------------------------------------

def apply_pulp_nav(view: discord.ui.View, step: str) -> None:
    """Replace the row of step buttons (five fit; a Pulp hero has six steps plus the sheet) with one
    select. The talents step uses row 4 for its own buttons."""
    if not isinstance(view, StepView):
        return
    for item in view.nav_items:
        view.remove_item(item)
    view.nav_items = []
    if step == "talents":
        return
    lang = view.ctx.lang
    options = [discord.SelectOption(label=label(NAV_CODES[s], lang, 100), value=s, default=s == step)
               for s in NAV_STEPS]
    options.append(discord.SelectOption(label=label("nav_sheet", lang, 100), value="sheet", emoji="📄"))
    extra = view.extra_nav
    if extra is not None:
        options.append(discord.SelectOption(label=extra.label, value="extra", emoji=extra.emoji))
    sel = discord.ui.Select(placeholder=label("pc_nav_ph", lang, 150), row=4, options=options)

    async def cb(interaction: discord.Interaction) -> None:
        target = sel.values[0]
        if target == "extra" and extra is not None:
            await extra.callback(interaction)
            return
        if target == "sheet":
            await view._to_sheet(interaction)
            return
        await view.show(interaction, target)
    sel.callback = cb  # type: ignore[assignment]
    view.pulp_nav = sel  # type: ignore[attr-defined]
    view.add_item(sel)
    view.nav_items = [sel]


# --- step: archetype (docs/PULP.md 1.2, 1.3) -----------------------------------------------------

def archetype_step(r: R, preview: Optional[str] = None, reroll: Sequence[str] = (),
                   previous_core: Optional[str] = None) -> Tuple[discord.Embed, "ArchetypeStepView"]:
    """``reroll`` and ``previous_core`` come from ``PulpService.set_archetype``: the
    characteristics the core-only re-roll would roll, and the old core when the core moved. The re-roll
    and keep choices are offered while the stored ``core_pending`` flag is set."""
    e = _base_embed(r, "archetype", "tr3_arch_footer")
    inv = r.inv
    current = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    from apps.discord_bot.creation import creation_standing as standing
    lines = [r.t("pc_arch_intro", formula=generation.CORE_FORMULA), ""]
    if r.svc.occupation_of(inv) is not None:          # the balance block, once there are budgets
        lines[:0] = [standing.balance(r), ""]
    lines.append(standing.once("pc_arch_current", r.lang, name=current.name, core=inv.core_characteristic)
                 if current is not None and inv.core_characteristic else r.t("pc_arch_none"))
    shown = pulp_data.archetype(preview) if preview else None
    core = inv.core_characteristic
    core_value = inv.characteristics.get(core) if core else None
    old = previous_core if previous_core and previous_core != core and previous_core in reroll else None
    offer = core_value is not None and shown is None and inv.core_pending
    if shown is not None:
        lines += ["", f"**{shown.name}** (p. {shown.page})"]
        if len(shown.core) == 1:
            core_text = r.t("pc_core_one", core=shown.core[0], formula=generation.CORE_FORMULA)
        else:
            core_text = r.t("pc_core_two", options=standing.joined("pc_or", shown.core),
                            formula=generation.CORE_FORMULA)
        e.add_field(name=r.t("pc_f_core"), value=core_text[:FIELD_LIMIT], inline=False)
        e.add_field(name=r.t("pc_f_arch_skills", points=shown.bonus_points)[:256],
                    value=_clip(_skill_list(r, shown.skills), FIELD_LIMIT), inline=False)
        n = talents_number(inv, r.svc.conn)          # the number THIS draft takes (campaign's or own)
        rule = [talent_rule_text(n, r.lang)]
        required = pulp_rules.required_talents(shown, n)
        if required:            # talent names are English-only data, said once
            rule.append(standing.once("pc_talent_required", r.lang, list=_talent_names(required)))
        if shown.recommended_talents and n >= 1:      # no recommendation when the hero takes none
            rule.append(standing.once("pc_talent_recommended", r.lang, list=_talent_names(shown.recommended_talents)))
        e.add_field(name=r.t("pc_f_talent_rule"), value=_clip(" ".join(rule), FIELD_LIMIT), inline=False)
        if shown.traits:                # the suggested traits, names only (English data, said once)
            e.add_field(name=r.t("sw_o_f_traits"), value=_clip(", ".join(shown.traits), FIELD_LIMIT), inline=False)
        if shown.suggested_occupations:
            e.add_field(name=r.t("pc_f_suggested"), value=_clip(", ".join(shown.suggested_occupations), FIELD_LIMIT),
                        inline=False)
        if shown.special:
            e.add_field(name=r.t("pc_f_special"), value=_clip(shown.special, FIELD_LIMIT), inline=False)
        hint = standing.each("pc_arch_core_hint") if len(shown.core) > 1 else ""
        lines += ["", r.t("pc_arch_confirm_hint", core_hint=hint)]
    elif offer:
        lines += ["", r.t("pc_arch_reroll_prompt", core=core, value=core_value, formula=generation.CORE_FORMULA)]
        if old:
            lines.append(r.t("pc_arch_reroll_old", old=old, value=inv.characteristics.get(old),
                             formula=generation.formulas(inv.ruleset)[old]))
    if shown is None:
        if current is None or not core:
            lines += ["", r.t("pc_next_choose_arch")]
        elif inv.missing_characteristics:
            lines += ["", r.t("pc_next_chars")]
        elif not offer:
            lines += ["", r.t("pc_next_talents")]
    e.description = _clip("\n".join(lines), 4096)
    return e, ArchetypeStepView(r.ctx, inv.id, preview=shown, current=current, core=core,
                                missing=bool(inv.missing_characteristics), reroll=offer, core_value=core_value,
                                previous_core=old)


class ArchetypeStepView(Question, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, preview: Optional[pulp_data.Archetype],
                 current: Optional[pulp_data.Archetype], core: Optional[str], missing: bool, reroll: bool,
                 core_value: Optional[int], previous_core: Optional[str] = None):
        super().__init__(ctx, investigator_id, "archetype")
        lang = ctx.lang
        self.preview = preview
        self.previous_core = previous_core
        self.core = core                  # the core the Keep button names
        shown_key = preview.key if preview else (current.key if current else None)
        options = [discord.SelectOption(
            label=a.name[:100], value=a.key, default=a.key == shown_key,
            description=label("pc_arch_option_desc", lang, 100, core=joined("pc_or", a.core)))   # each language once
            for a in pulp_data.archetypes().values()]
        self.arch_select = discord.ui.Select(placeholder=label("pc_arch_ph", lang, 150), row=0, options=options[:25])
        self.arch_select.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.arch_select)
        self.core_buttons: List[discord.ui.Button] = []
        if preview is not None:
            for c in preview.core:
                text = (label("pc_btn_take_arch", lang, 80, name=preview.name, core=c) if len(preview.core) == 1
                        else label("pc_btn_core", lang, 80, name=preview.name, core=c))
                b = discord.ui.Button(label=text, row=1, style=discord.ButtonStyle.success)
                b.callback = self._take(preview.key, c)  # type: ignore[assignment]
                self.core_buttons.append(b)
                self.add_item(b)
            return
        if reroll and core:
            text = (label("pc_btn_reroll_core_old", lang, 80, core=core, old=previous_core) if previous_core
                    else label("pc_btn_reroll_core", lang, 80, core=core))
            b = discord.ui.Button(label=text, emoji="🎲", row=2, style=discord.ButtonStyle.primary)
            b.callback = self._reroll  # type: ignore[assignment]
            self.reroll_button = b
            self.add_item(b)
            keep = discord.ui.Button(label=label("pc_btn_keep_core", lang, 80, core=core, value=core_value), row=2,
                                     style=discord.ButtonStyle.secondary)
            keep.callback = self._keep  # type: ignore[assignment]
            self.keep_button = keep
            self.add_item(keep)
        elif current is not None and core:
            if missing:
                b = discord.ui.Button(label=label("pc_btn_roll_now", lang, 80), emoji="🎲", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._roll  # type: ignore[assignment]
                self.roll_button = b
                self.add_item(b)
                self.waiting = b
            else:
                b = discord.ui.Button(label=label("pc_btn_next_talents", lang, 80), emoji="▶️", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._goto("talents")  # type: ignore[assignment]
                self.next_button = b
                self.add_item(b)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "archetype", preview=self.arch_select.values[0])

    def _take(self, key: str, core: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.take(interaction, key, core)
        return cb

    async def take(self, interaction: discord.Interaction, key: str, core: str) -> None:
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:
                names = skill_names(conn, lang)          # before: the change may remove a definition
                result = PulpService(conn).set_archetype(self.ctx.owner_id, self.investigator_id, key, core,
                                                         expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        arch = pulp_data.archetype(result.archetype_key)
        content = render("pc_arch_saved", lang, name=arch.name if arch else key, core=result.core)
        if result.dropped:
            content += "\n" + render("pc_arch_dropped", lang,
                                     list=", ".join(f"{names.get(k, k)} {v}" for k, v in result.dropped))
        # the service says whether the core value present is a core roll, and what a re-roll would roll.
        reroll = tuple(result.core_reroll) if (result.core_unrolled or result.core_reroll) else ()
        await self.show(interaction, "archetype", content=_clip(content, CONTENT_LIMIT), reroll=reroll,
                        previous_core=result.previous_core, rev=None)    # notes of the write just made

    async def _reroll(self, interaction: discord.Interaction) -> None:
        """Re-roll just the core characteristic on the core dice, and the old core on its standard dice
        when the core moved (InvestigatorService.reroll_core)."""
        lang = self.ctx.lang
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.investigator_id, self.rev)    # out of date first
                before = svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
                after = svc.reroll_core(self.ctx.owner_id, self.investigator_id, rng=make_rng(),
                                        previous_core=self.previous_core, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        core = after.core_characteristic
        lines = [render("pc_rerolled_core", lang, core=core, formula=generation.CORE_FORMULA,
                        old=_dash(before.characteristics.get(core)), new=after.characteristics.get(core))]
        old = self.previous_core
        if old and old != core and before.characteristics.get(old) != after.characteristics.get(old):
            lines.append(render("pc_rerolled_old", lang, core=old, formula=generation.formulas(after.ruleset)[old],
                                old=_dash(before.characteristics.get(old)), new=after.characteristics.get(old)))
        await self.show(interaction, "talents", content="\n".join(lines))

    async def _keep(self, interaction: discord.Interaction) -> None:
        """Keep the core characteristic's present value (InvestigatorService.keep_core). The service
        is told which characteristic this button named and refuses if the core has moved since."""
        try:
            with service(self.ctx) as svc:
                inv = svc.keep_core(self.ctx.owner_id, self.investigator_id, core=self.core or "",
                                    expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        core = inv.core_characteristic
        await self.show(interaction, "talents", content=render("pc_core_kept", self.ctx.lang, core=core,
                                                                value=inv.characteristics.get(core)))

    async def _roll(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import ask_before_roll
        try:
            if await ask_before_roll(interaction, self.ctx, self.investigator_id, self.rev):
                return
            with self.roll_button.question.answering(interaction, "roll"), service(self.ctx) as svc:
                inv = svc.roll_characteristics(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "talents", content=rolled_text(inv, self.ctx.lang))


def _dash(value: Optional[int]) -> str:
    return "—" if value is None else str(value)


def rolled_text(inv: Investigator, lang: str) -> str:
    """What was rolled, with each characteristic's dice (docs/PULP.md 1.3, 1.5)."""
    core = inv.core_characteristic if inv.is_pulp else None
    f = generation.formulas(inv.ruleset, core)
    parts = []
    for key, formula in f.items():
        value = inv.luck if key == "LUCK" else inv.characteristics.get(key)
        name = "Luck" if key == "LUCK" else key
        tag = f" ({render('pc_core_tag', lang)})" if key == core else ""
        parts.append(f"**{name}** {value} = {formula}{tag}")
    return _clip(render("pc_rolled", lang, list=" · ".join(parts)) + "\n" + render("arr_hint", lang), CONTENT_LIMIT)


# --- step: talents (docs/PULP.md 1.8, 1.9) -------------------------------------------------------

def _tables() -> List[Tuple[str, int]]:
    """(table key, its 1D4 roll), in the order of the 1D4."""
    return [(key, d4) for d4, key in sorted(pulp_rules.talent_table_order().items())]


def talents_step(r: R) -> Tuple[discord.Embed, "TalentsStepView"]:
    from apps.discord_bot.creation import creation_standing as standing
    e = _base_embed(r, "talents", "tr3_talent_footer")
    inv = r.inv
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    n = talents_number(inv, r.svc.conn)
    chosen = creation_talents(r.svc.conn, inv.id)
    from cocbot.campaigns.creation import talents_bound          # the campaign's number binds a draft
    errors, warnings = pulp_rules.talent_problems(chosen, arch, n, talents_bound(r.svc.conn, inv))
    lines = [r.t("ha_tal_intro_0" if n == 0 else "pc_tal_intro", n=n), "",      # at 0, nothing to choose
             r.t("pc_tal_count", have=len(chosen), n=n)]
    if r.svc.occupation_of(inv) is not None:          # the balance block, once there are budgets
        lines[:0] = [standing.balance(r), ""]
    required = pulp_rules.required_talents(arch, n)          # the creation check's own rule
    if required:            # talent names are English-only data, said once
        lines.append(standing.once("pc_talent_required", r.lang, list=_talent_names(required)))
    if arch is not None and arch.recommended_talents and n >= 1:      # none when the hero takes none
        lines.append(standing.once("pc_talent_recommended", r.lang, list=_talent_names(arch.recommended_talents)))
    if chosen:
        lines.append("")
        line_lang = "en" if r.lang == "both" else r.lang      # English data: no doubled lines
        held = {str(k): k for k in inv.talents}              # each with its choice ("Fast Load: Handgun")
        for k in chosen:
            t = pulp_data.talent(k)
            lines.append("• " + render("pc_tal_line", line_lang, name=talent_display(held.get(k, k)) if t else k,
                                       summary=t.summary if t else ""))
    else:
        lines.append(r.t("pc_tal_none"))
    if errors or warnings:
        lines += ["", r.t("pc_tal_problems")]
        lines += [f"❌ {r.t(m.code, **m.params)}" for m in errors] + [f"• {r.t(m.code, **m.params)}" for m in warnings]
    decided = creation_rules(r.svc.conn, inv)          # the campaign's number, when it decides it
    lines += ["", r.t("ha_tal_setting_campaign_1" if n == 1 else "ha_tal_setting_campaign", n=n,
                      campaign=decided.campaign.name) if decided.talents is not None
              else r.t(standing.counted("pc_tal_setting", n), n=n)]
    if not errors:
        lines += ["", "**" + r.t("pc_btn_next_occupation") + "** ▶"]
    e.description = _clip("\n".join(lines), 4096)
    return e, TalentsStepView(r.ctx, inv.id, chosen, n, held=inv.talents)


class TalentsStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, chosen: List[str], n: int, held: Sequence[str] = ()):
        super().__init__(ctx, investigator_id, "talents")
        for item in self.nav_items:          # row 4 holds this step's own buttons
            self.remove_item(item)
        self.nav_items = []
        lang = ctx.lang
        self.chosen, self.n, self.held = list(chosen), n, tuple(held)
        self.open = max(0, n - len(self.chosen))     # talents "Roll randomly" adds
        talents = pulp_data.talents().values()
        self.table_selects: Dict[str, discord.ui.Select] = {}
        for row, (table, _) in enumerate(_tables()):
            entries = sorted((t for t in talents if t.table == table), key=lambda t: t.roll)
            options = [discord.SelectOption(label=t.name[:100], value=t.key, description=_clip(t.summary, 100),
                                            default=t.key in self.chosen) for t in entries]
            # a list holding more of the hero's talents than the number in force (its campaign lowered
            # it, even to 0) stays usable, so they can be removed; adding is judged by the service
            held_here = sum(1 for t in entries if t.key in self.chosen)
            sel = discord.ui.Select(
                placeholder=label("pc_tal_ph", lang, 150, table=each(f"pc_table_{table}")), row=row,
                options=options[:25], min_values=0, max_values=max(1, min(len(options), max(n, held_here))),
                disabled=n == 0 and held_here == 0)
            sel.callback = self._on_table(table)  # type: ignore[assignment]
            self.table_selects[table] = sel
            self.add_item(sel)
        rnd = discord.ui.Button(label=label("pc_btn_random_open", lang, 80, n=self.open), emoji="🎲", row=4,
                                style=discord.ButtonStyle.secondary, disabled=self.open == 0)
        rnd.callback = self._random  # type: ignore[assignment]
        self.random_button = rnd
        self.add_item(rnd)
        back = discord.ui.Button(label=label("pc_nav_archetype", lang, 80), emoji="◀️", row=4,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._goto("archetype")  # type: ignore[assignment]
        self.add_item(back)
        nxt = discord.ui.Button(label=label("pc_btn_next_occupation", lang, 80), emoji="▶️", row=4,
                                style=discord.ButtonStyle.primary)
        nxt.callback = self._goto("occupation")  # type: ignore[assignment]
        self.next_button = nxt
        self.add_item(nxt)
        sheet = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=4,
                                  style=discord.ButtonStyle.secondary)
        sheet.callback = self._to_sheet  # type: ignore[assignment]
        self.add_item(sheet)
        from apps.discord_bot.creation.pulp_talent_choice import choosable
        if choosable(self.held):                    # make or change a talent's choice
            ch = discord.ui.Button(label=label("hc_btn_choices", lang, 80), emoji="📝", row=4,
                                   style=discord.ButtonStyle.secondary)
            ch.callback = self._choices  # type: ignore[assignment]
            self.add_item(ch)

    def _redrawer(self, interaction: discord.Interaction):
        """After a choice this step asked for is answered, this step's message (the one ``interaction`` answered
        by editing it) is drawn again: the choice shown, the current revision held."""
        async def redraw() -> None:
            from apps.discord_bot.creation.creation_views import render_step
            try:
                embed, view = render_step(self.ctx, self.investigator_id, "talents")
                await interaction.edit_original_response(embed=embed, view=view)
            except (CharacterError, discord.HTTPException):     # the step moved on, or its message is gone
                return
            self.stop()
        return redraw

    async def _choices(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.pulp_talent_choice import ChooseTalentView
        await interaction.response.defer()          # this step's message stays the one the answer redraws
        await replies.private(interaction, render("hc_choose_ph", self.ctx.lang),
                              view=ChooseTalentView(self.ctx.db_path, self.ctx.lang, self.ctx.owner_id, self.investigator_id, self.held,
                                  redraw=self._redrawer(interaction)))

    def _on_table(self, table: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.save_table(interaction, table, list(self.table_selects[table].values))
        return cb

    async def save_table(self, interaction: discord.Interaction, table: str, picked: Sequence[str]) -> None:
        """The talents of one table become picked; the other tables' talents stay as they were."""
        keep = [k for k in self.chosen if pulp_data.talent(k) is None or pulp_data.talent(k).table != table]
        await self.save(interaction, keep + [k for k in picked if k not in keep])

    async def save(self, interaction: discord.Interaction, keys: Sequence[str], content: Optional[str] = None) -> None:
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:     # the hero's own number of talents
                result = PulpService(conn).set_creation_talents(self.ctx.owner_id, self.investigator_id, list(keys),
                                                                expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        # a line carrying English-only talent names is shown once, in English, in bilingual mode
        saved = (render("pc_tal_saved", data_lang(lang), list=_talent_names(result.talents)) if result.talents
                 else render("pc_tal_cleared", lang))
        await self.show(interaction, "talents", content=_clip((content + "\n" if content else "") + saved,
                                                             CONTENT_LIMIT))
        from apps.discord_bot.creation.pulp_talent_choice import ask_choice      # a new talent's choice, asked now
        for k in result.talents:
            if k not in self.chosen:
                await ask_choice(interaction, self.ctx.db_path, lang, self.investigator_id, k,
                                 redraw=self._redrawer(interaction))

    async def _random(self, interaction: discord.Interaction) -> None:
        """Roll the talents the hero's setting leaves open, never one the hero already holds; the
        talents already chosen stay."""
        lang = self.ctx.lang
        if self.open == 0:
            from apps.discord_bot.creation.creation_standing import counted
            await self.show(interaction, "talents", content=render(counted("pc_random_none", self.n), lang, n=self.n))
            return
        rolled = random_talents(self.open, make_rng(), exclude=self.held)
        by_d4 = {d4: key for key, d4 in _tables()}
        dl = data_lang(lang)          # the rolled talent names once, in English, in bilingual mode
        lines = [render("pc_random_roll", dl, table_roll=x.table_roll,
                        table=render(f"pc_table_{by_d4[x.table_roll]}", dl), entry_roll=x.entry_roll,
                        name=pulp_data.talent(x.key).name) for x in rolled]
        await self.save(interaction, self.chosen + [x.key for x in rolled],
                        content=render("pc_random_done", dl, rolls="; ".join(lines)))


# --- allocation: archetype points (docs/PULP.md 1.13) --------------------------------------------

def archetype_points_screen(r: R, check, apage: int = 0, alloc_page: int = 0, mode: str = MODE_SET,
                            named: Sequence[str] = (), focus: Optional[str] = None,
                            named_specs: Sequence[Tuple[str, str, str]] = (),
                            ) -> Tuple[discord.Embed, "ArchetypePointsView"]:
    """``named``: specializations just named on this screen, listed until points are saved on them
    (``named_specs``: the (key, family, label) of those not defined yet: the save that gives one points
    defines it); ``focus``: open the page holding that skill."""
    inv = r.inv
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    if arch is None:
        raise InvalidState(Msg("archetype_required"))
    listed = archetype_skill_keys(r.svc.conn, inv, named)
    families = [k for k in listed if specs.is_family(k)]          # the "name one" entries: no points
    keys = [k for k in listed if not specs.is_family(k)]
    pages = [keys[i:i + ALLOC_PAGE] for i in range(0, len(keys), ALLOC_PAGE)] or [[]]
    if focus in keys:
        apage = keys.index(focus) // ALLOC_PAGE
    apage = min(max(0, apage), len(pages) - 1)
    arch_points = load_archetype_points(r.svc.conn, inv.id)
    points = load_points(r.svc.conn, inv.id)
    bases = skill_bases(r.svc.conn, inv)
    for key, family, _, *base in named_specs:             # named, not saved yet: the base given, else the family's
        bases.setdefault(key, base[0] if base else bases.get(family))
    rows = {row.key: row for row in check.rows}
    e = _base_embed(r, "allocation")
    # the forms here follow the mode too
    how = r.t("alloc_how_set" if mode == MODE_SET else "alloc_how_add") + " " + r.t("alloc_how_together")
    from apps.discord_bot.creation.creation_standing import balance, once     # the balance block; the name once
    e.description = _clip(balance(r, check) + "\n\n" + once("pc_ap_intro", r.lang, name=arch.name)
                          + "\n" + how, 4096)
    lines = []
    values: Dict[str, Tuple[int, int, Optional[int]]] = {}
    for k in pages[apage]:
        base = bases.get(k)
        occ, interest = points.get(k, (0, 0))
        a = arch_points.get(k, 0)
        total = rows[k].total if k in rows else (base or 0) + occ + interest + a
        pkg = rows[k].package_points if k in rows else 0          # every pool the total has points from
        lines.append(once("u1_ap_row_pkg" if pkg else "u1_ap_row", r.lang, skill=r.names.get(k, k),   # name: both
                          base="?" if base is None else base, occ=occ, int=interest, arch=a, pkg=pkg,
                          total="?" if base is None else total))      # total first
        values[k] = (0 if base is None else base, a, None if base is None else total)
    e.add_field(name=r.t("pc_ap_page_field", p=apage + 1, pages=len(pages))[:256],
                value=_clip("\n".join(lines) or "—", FIELD_LIMIT), inline=False)
    if families:
        e.add_field(name=r.t("spec_btn_add")[:256],
                    value=_clip("\n".join(r.t("spec_ap_entry", skill=f) for f in families), FIELD_LIMIT), inline=False)
    adds = [(f, r.lbl("spec_btn_add", 80) if len(families) == 1 else r.lbl("spec_btn_add_family", 80, skill=f))
            for f in families]
    return e, ArchetypePointsView(r.ctx, inv.id, pages[apage], apage, len(pages), r.names, values,
                                  check.archetype_remaining, alloc_page, mode, adds=adds, named=named,
                                  named_specs=named_specs)


class ArchetypePointsView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], apage: int, pages: int,
                 names: Dict[str, str], values: Dict[str, Tuple[int, int, Optional[int]]], left: Optional[int],
                 alloc_page: int = 0, mode: str = MODE_SET, adds: Sequence[Tuple[str, str]] = (),
                 named: Sequence[str] = (), named_specs: Sequence[Tuple[str, str, str]] = ()):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.keys, self.apage, self.names, self.values, self.left = keys, apage, names, values, left
        self.alloc_page, self.mode, self.named, self.named_specs = alloc_page, mode, tuple(named), tuple(named_specs)
        self.add_buttons = []
        for family, text in list(adds)[:5]:      # "Add a specialization…" (docs/PULP.md "Specializations")
            b = discord.ui.Button(label=text[:80], emoji="➕", row=1, style=discord.ButtonStyle.success)
            b.callback = self._add(family)  # type: ignore[assignment]
            self.add_buttons.append(b)
            self.add_item(b)
        edit = discord.ui.Button(label=label("pc_btn_ap_edit", lang, 80), emoji="✏️", row=0,
                                 style=discord.ButtonStyle.primary, disabled=not keys)
        edit.callback = self._edit  # type: ignore[assignment]
        self.edit_button = edit
        self.add_item(edit)
        for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
            b = discord.ui.Button(label=label(code, lang, 80), row=0, style=discord.ButtonStyle.secondary,
                                  disabled=not (0 <= apage + delta < pages))
            b.callback = self._page(delta)  # type: ignore[assignment]
            self.add_item(b)
        back = discord.ui.Button(label=label("btn_back", lang, 80), emoji="↩️", row=0,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", screen="archetype", apage=self.apage + delta,
                            page=self.alloc_page, mode=self.mode, named=self.named, named_specs=self.named_specs)
        return cb

    def _add(self, family: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                            mode=self.mode, named=self.named, naming=family, named_specs=self.named_specs)
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ArchetypePointsModal(self))

    async def submit(self, interaction: discord.Interaction, proposals: Dict[str, Optional[int]],
                     parse_errors: List[Msg]) -> None:
        lang = self.ctx.lang
        from apps.discord_bot.creation.point_forms import _carry, _receipt_names
        with creation(self.ctx) as (_, svc):
            # the page's specializations, and their names, read before the save: it may remove a definition
            # (its last use), which a later save on the screen makes again
            carry = _carry(svc.conn, [*self.keys, *self.named, *proposals], self.named_specs)
            names, nbl = _receipt_names(svc.conn, lang, carry)
            names = {**self.names, **names}
            # only the names given points are defined by this save; the others stay named on the screen
            named_specs = tuple(p for p in carry if p[0] in proposals)
            read = {}                    # after the service call the next screen is read again (its revision too)
            if parse_errors:
                result = ArchetypeBatchResult([], list(parse_errors), 0, 0, 0, {})
            else:
                read = {"rev": None}
                try:
                    _, result = svc.allocate_archetype(self.ctx.owner_id, self.investigator_id, proposals, self.mode,
                                                       pending=named_specs, expect_rev=self.rev)
                except ArchetypeRejected as e:
                    result = e.result
                except CharacterError as e:
                    await replies.reply_error(interaction, e, self.ctx.db_path)
                    return
        await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                        mode=self.mode, named=self.named, named_specs=carry,
                        content=archetype_result_text(result, names, lang, nbl), **read)


class ArchetypePointsModal(OwnedModal):
    """Archetype points for the skills of one page (at most 5), saved as one atomic batch."""

    def __init__(self, parent: ArchetypePointsView):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("pc_ap_modal" if parent.mode == MODE_SET else "pc_ap_modal_add", lang, 45,
                                           left="—" if parent.left is None else parent.left),
                         parent.investigator_id, rev=parent.rev)
        self.parent = parent
        tag_form(self, parent)
        self.inputs: Dict[str, Tuple[discord.ui.TextInput, int]] = {}
        set_mode = parent.mode == MODE_SET
        for key in parent.keys:
            _, current, total = parent.values.get(key, (0, 0, 0))
            field = points_field_label(lang, parent.names.get(key, key), total, "archetype", current)
            if set_mode:
                ti = self.add_text(field, current, max_length=3, placeholder=label("pc_ap_ph", lang, 100))
            else:                                  # adding and removing, as on the other point forms
                ti = self.add_text(field, max_length=4, placeholder=label("field_ph_add", lang, 100))
            self.inputs[key] = (ti, current)

    def proposals(self) -> Tuple[Dict[str, Optional[int]], List[Msg]]:
        out: Dict[str, Optional[int]] = {}
        errors: List[Msg] = []
        for key, (ti, current) in self.inputs.items():
            if signed_in_set(ti.value, self.parent.mode):
                errors.append(Msg("batch_signed_in_set", {}, skill=key, text=ti.value.strip()))
                continue
            try:
                value = parse_points(ti.value, self.parent.mode, current)
            except ValueError as e:
                errors.append(Msg("batch_bad_number", {}, skill=key, text=str(e)))
                continue
            if value is not None:
                out[key] = value
        return out, errors

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()                              # out of date before what was typed is judged
        proposals, errors = self.proposals()
        await self.parent.submit(interaction, proposals, errors)

    def redraw(self):
        return self.parent.redraw()          # the archetype points screen the form was opened from


PULP_STEPS = {"archetype": archetype_step, "talents": talents_step}


# --- editor panels: Pulp options and the ruleset switch -----------------------------------------

def render_options(ctx: Ctx, investigator_id: int, in_campaign: Optional[bool] = None
                   ) -> Tuple[discord.Embed, "PulpOptionsView"]:
    """in_campaign None (every screen's own call): whether the hero plays in this channel's campaign is read
    from storage now, never carried from the screen that opened or drew this one."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if in_campaign is None:
            in_campaign = campaign_context_for(svc, inv, ctx.channel_id) is not None
        decided = creation_rules(svc.conn, inv)       # a campaign that decides the number of talents
        from apps.discord_bot.creation.campaign_choice_views import campaign_control_shown
        campaign_button = campaign_control_shown(svc.conn, inv, ctx.owner_id, ctx.guild_id)
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_options', lang)}"[:256], color=discord.Color.dark_gold())
    body = render("pc_options_body", lang, hp=hp_rule_text(inv, lang))
    if inv.status == STATUS_DRAFT and decided.talents is not None:
        body += "\n\n" + render("ha_options_talents_campaign", lang, n=decided.talents, campaign=decided.campaign.name)
        body += "\n\n" + render("pc_options_switch_note", lang)
    elif inv.status == STATUS_DRAFT:
        body += "\n\n" + render("pc_options_talents", lang, n=inv.creation_talents)
        body += "\n\n" + render("pc_options_switch_note", lang)
    else:          # both settings are for drafts only
        body += "\n\n" + render("pc_options_finished", lang)
    if in_campaign:
        body += "\n\n" + render("pc_options_campaign", lang)
    with service(ctx) as svc:
        forced = low_hp_in_force(svc.conn, inv)
        hp = hp_in_force(svc.conn, inv).derived().hp_max
    if forced is not None:
        body += "\n\n" + render("fx13p_low_hp_campaign_low" if forced else "fx13p_low_hp_campaign_full", lang,
                                campaign=decided.campaign.name, hp="—" if hp is None else hp)
    e.description = _clip(body, 4096)
    view = PulpOptionsView(ctx, inv, in_campaign, campaign_talents=decided.talents, campaign_button=campaign_button,
                           low_decided=forced is not None)
    return e, tag(view, "options", inv.id)


class PulpOptionsView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, in_campaign: bool = False,
                 campaign_talents: Optional[int] = None, campaign_button: bool = False, low_decided: bool = False):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.in_campaign = inv, in_campaign
        self.rev = inv.rev
        draft = inv.status == STATUS_DRAFT
        low = discord.ui.Button(label=label("pc_btn_low_off" if inv.low_pulp_hp else "pc_btn_low_on", lang, 80),
                                emoji="❤️", row=0, style=discord.ButtonStyle.primary, disabled=not draft or low_decided)
        low.callback = self._toggle_low  # type: ignore[assignment]
        self.low_button = low
        self.add_item(low)
        self.switch_button = None
        self.talents_select = None
        if draft:          # talents at creation, 0-4 (docs/PULP.md 1.8, 1.20)
            # while a campaign decides the number, it is shown and the select is disabled
            shown = inv.creation_talents if campaign_talents is None else campaign_talents
            ph = (label("pc_talents_allowed_ph", lang, 150, n=shown) if campaign_talents is None
                  else label("ha_talents_ph_campaign", lang, 150, n=shown))
            sel = discord.ui.Select(
                placeholder=ph, row=1, disabled=campaign_talents is not None,
                options=[discord.SelectOption(label=label("pc_talents_allowed_opt_1" if n == 1 else "pc_talents_allowed_opt", lang, 100, n=n), value=str(n),
                                              default=n == shown) for n in range(0, 5)])
            sel.callback = self._on_talents  # type: ignore[assignment]
            self.talents_select = sel
            self.add_item(sel)
        if draft:
            sw = discord.ui.Button(label=label("pc_btn_switch_coc7e", lang, 80), row=0,
                                   style=discord.ButtonStyle.secondary)
            sw.callback = self._switch  # type: ignore[assignment]
            self.switch_button = sw
            self.add_item(sw)
        back = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=2,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)
        self.campaign_button = None
        if draft and campaign_button:          # the campaign this hero is made for (when there is one)
            cb = discord.ui.Button(label=label("ha_btn_campaign", lang, 80), emoji="🎯", row=2,
                                   style=discord.ButtonStyle.secondary)
            cb.callback = self._campaign  # type: ignore[assignment]
            self.campaign_button = cb
            self.add_item(cb)

    async def _campaign(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.campaign_choice_views import show_campaign_choice
        await show_campaign_choice(interaction, self.ctx, self.inv.id, "options")

    async def _on_talents(self, interaction: discord.Interaction) -> None:
        await self.set_talents(interaction, self.talents_select.values[0])

    async def set_talents(self, interaction: discord.Interaction, value: str) -> None:
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)             # out of date first
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                after = svc.set_talents_allowed(self.ctx.owner_id, self.inv.id, value, expect_rev=self.rev)
            embed, view = render_options(self.ctx, self.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = render("pc_talents_allowed_done", self.ctx.lang, old=before.creation_talents,
                         new=after.creation_talents)
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    async def _toggle_low(self, interaction: discord.Interaction) -> None:
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)             # out of date first
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if not before.is_pulp:
                    raise InvalidState(Msg("pulp_only"))
                after = svc.set_low_pulp_hp(self.ctx.owner_id, self.inv.id, not before.low_pulp_hp, expect_rev=self.rev)
            embed, view = render_options(self.ctx, self.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        old, new = before.derived().hp_max, after.derived().hp_max
        content = render("pc_low_done", self.ctx.lang, old="—" if old is None else old, new="—" if new is None else new)
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    async def _switch(self, interaction: discord.Interaction) -> None:
        await show_ruleset(interaction, self.ctx, self.inv.id)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id)

    def redraw(self) -> Tuple[discord.Embed, "PulpOptionsView"]:
        return render_options(self.ctx, self.inv.id)


async def show_options(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                       in_campaign: Optional[bool] = None) -> None:
    try:
        embed, view = render_options(ctx, investigator_id, in_campaign)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# The codes InvestigatorService.switch_ruleset reports as cleared, in its order.
CLEARED_CODES = ("characteristics", "luck", "current_values", "archetype", "low_pulp_hp", "talents_allowed", "talents",
                 "archetype_points", "occupation", "ruleset_skills")


def switch_pools(conn, investigator_id: int, drops_occupation: bool) -> List[Tuple[str, int]]:
    """The pools of points a ruleset switch clears, with the points spent in each now
    ((pool, points), spent ones only): every pool when the occupation goes (InvestigatorService.switch_ruleset deletes
    every points row then), else the archetype's alone. Points on skills the new ruleset lacks are in "ruleset_skills"."""
    r = conn.execute("SELECT COALESCE(SUM(occupation_points), 0), COALESCE(SUM(interest_points), 0), "
                     "COALESCE(SUM(package_points), 0), COALESCE(SUM(archetype_points), 0) "
                     "FROM investigator_skill_points WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    spent = dict(zip(("occupation", "interest", "package", "archetype"), (int(x or 0) for x in r)))
    pools = ("occupation", "interest", "package", "archetype") if drops_occupation else ("archetype",)
    return [(p, spent[p]) for p in pools if spent[p]]


def cleared_text(codes: Sequence[str], lang: str) -> str:
    """The cleared codes as words, one list."""
    return render("pc_list_sep", lang).join(render(f"pc_cleared_{c}", lang) for c in codes)


def render_ruleset(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "RulesetView"]:
    """The switch confirmation: what the rules change (docs/PULP.md 1.3-1.7) and exactly what the switch
    would clear for this hero (InvestigatorService.preview_switch_ruleset; its refusals,
    such as an age outside 15-90, come before any button)."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("ruleset_draft_only"))
        target = COC7E if inv.is_pulp else PULP
        will_clear = svc.preview_switch_ruleset(ctx.owner_id, investigator_id, target)
        pools = switch_pools(svc.conn, investigator_id, "occupation" in will_clear)
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_rules', lang, rules=rules_name(target, lang))}"[:256],
                      color=discord.Color.dark_gold())
    clears = (render("pc_ruleset_will_clear", lang, list=cleared_text(will_clear, lang)) if will_clear
              else render("pc_ruleset_clears_nothing", lang))
    if pools:                           # every pool of points it clears, with what is spent now
        clears += "\n" + render("cs_p_switch_pools", lang, list=render("pc_list_sep", lang).join(
            render(f"cs_p_pool_{p}", lang, n=n) for p, n in pools))
        if any(p == "package" for p, _ in pools):
            clears += "\n" + render("cs_p_switch_package_kept", lang)
    e.description = "\n\n".join([
        render("pc_ruleset_to_pulp" if target == PULP else "pc_ruleset_to_coc7e", lang, name=inv.name,
               luck_old=generation.formulas(inv.ruleset)["LUCK"], luck_new=generation.formulas(target)["LUCK"]),
        clears])[:4096]
    return e, RulesetView(ctx, inv, target)


class RulesetView(Question, OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, target: str):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.target = inv, target
        self.rev = inv.rev
        ok = discord.ui.Button(label=label("pc_btn_switch_pulp" if target == PULP else "pc_btn_switch_coc7e", lang, 80),
                               row=0, style=discord.ButtonStyle.danger)
        ok.callback = self._confirm  # type: ignore[assignment]
        self.confirm_button = ok
        self.add_item(ok)
        cancel = discord.ui.Button(label=label("btn_cancel", lang, 80), row=0, style=discord.ButtonStyle.secondary)
        cancel.callback = self._cancel  # type: ignore[assignment]
        self.cancel_button = cancel
        self.add_item(cancel)
        self.ask(ctx.db_path, "sheet.ruleset", "opener", user=ctx.owner_id, investigator=inv.id,
                 channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev, target=target))

    async def _confirm(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        lang = self.ctx.lang
        try:
            with self.answering(interaction, "switch"), service(self.ctx) as svc:
                switch = svc.switch_ruleset(self.ctx.owner_id, self.inv.id, self.target, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        inv = switch.investigator
        content = render("pc_ruleset_done", lang, rules=rules_name(inv.ruleset, lang))
        if switch.cleared:          # what the service cleared
            content += "\n" + render("pc_ruleset_cleared", lang, list=cleared_text(switch.cleared, lang))
        await refresh_panel(interaction, self.ctx, inv.id, content=_clip(content, CONTENT_LIMIT))

    async def _cancel(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id, content=render("pc_cancelled", self.ctx.lang))

    def redraw(self) -> Tuple[discord.Embed, "RulesetView"]:
        return render_ruleset(self.ctx, self.inv.id)


async def show_ruleset(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    try:
        embed, view = render_ruleset(ctx, investigator_id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# --- characteristic entry (docs/PULP.md 1.3, 1.5, 1.18) ------------------------------------------

def characteristic_input(inv: Investigator, key: str, lang: str) -> Tuple[str, str]:
    """(label, placeholder) of a Pulp hero's characteristic field: the Pulp dice and the quick-fire hint."""
    core = inv.core_characteristic
    formula = generation.formulas(inv.ruleset, core)[key]
    name = Msg("res_luck") if key == "LUCK" else key
    if key == core:
        text = label("pc_char_core_label", lang, 45, key=name, formula=formula)
        if generation.investigator_max(inv, key) > generation.CHARACTERISTIC_MAX:      # a finished
            return text, generation.characteristic_range(inv, key)                      # hero's core POW or SIZ
        return text, label("pc_quickfire_core", lang, 100, value=generation.QUICK_FIRE_CORE)
    text = label("pc_char_label", lang, 45, key=name, formula=formula)
    if key == "LUCK":
        return text, "0-99"
    if generation.investigator_max(inv, key) > generation.CHARACTERISTIC_MAX:      # a finished hero
        return text, generation.characteristic_range(inv, key)                      # (no quick-fire hint then)
    others = ", ".join(str(v) for v in generation.QUICK_FIRE_OTHERS)
    return text, label("pc_quickfire_other", lang, 100, values=others)


__all__ = [
    "ArchetypePointsModal", "ArchetypePointsView", "ArchetypeStepView", "PULP_STEPS", "PulpOptionsView",
    "RulesetView", "TalentsStepView", "apply_pulp_nav", "archetype_points_screen", "archetype_step",
    "characteristic_input", "creation_talents", "pulp_next_step", "render_options",
    "render_ruleset", "rolled_text", "show_options", "show_ruleset", "talents_number", "talents_step",
]
