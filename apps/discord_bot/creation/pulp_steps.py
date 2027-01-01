"""Build the Archetype and Talents screens and describe the draft's talent choices."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import discord

from engine.discord import step_layout
from engine.text import limits

from apps.discord_bot.creation import creation_display
from apps.discord_bot.creation.creation_views import StepContext, base_embed

from cocbot.campaigns.creation import creation_rules, talents_bound, talents_in_force
from cocbot.characters.models import Investigator
from engine.text.i18n import render
from cocbot.mechanics import generation
from cocbot.pulp import data as pulp_data, rules as pulp_rules
from cocbot.pulp import hero_creation
from cocbot.ui.talent_text import talent_display


def talents_number(inv: Investigator, conn=None) -> int:
    """Talents this hero takes at creation: its own setting, 0-4 (docs/PULP.md 1.8, 1.20), or
    (given the connection) its campaign's number when that decides it (cocbot.campaigns.creation.talents_in_force)."""
    if conn is None:
        return int(inv.creation_talents)
    return talents_in_force(conn, inv)


def talent_rule_text(n: int, lang: str) -> str:
    """How many talents a draft takes, said in words that fit the number (0, 1, more)."""
    return render("ha_talent_rule_0" if n == 0 else "ha_talent_rule_1" if n == 1 else "pc_talent_rule", lang, n=n)


def _skill_list(r: StepContext, tokens: Sequence[str]) -> str:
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


# --- step: archetype (docs/PULP.md 1.2, 1.3) -----------------------------------------------------

def archetype_step(r: StepContext, preview: Optional[str] = None, reroll: Sequence[str] = (),
                   previous_core: Optional[str] = None, page: Optional[int] = None,
                   ) -> Tuple[discord.Embed, "ArchetypeStepView"]:
    """``reroll`` and ``previous_core`` come from ``PulpService.set_archetype``: the
    characteristics the core-only re-roll would roll, and the old core when the core moved. The re-roll
    and keep choices are offered while the stored ``core_pending`` flag is set. ``page``: the page of the
    archetype menu, when there are more than one menu holds (None: the page of the one shown)."""
    from apps.discord_bot.creation.pulp_creation_views import ArchetypeStepView
    inv = r.inv
    current = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    lines = [r.t("pc_arch_intro", formula=generation.CORE_FORMULA)]
    if r.svc.occupation_of(inv) is not None:          # the balance block, once there are budgets
        lines[:0] = [creation_display.balance(r), ""]
    shown = pulp_data.archetype(preview) if preview else None
    if current is not None and inv.core_characteristic:
        lines.append("")
        lines.append(creation_display.once("pc_arch_current", r.lang, name=current.name, core=inv.core_characteristic))
    elif shown is None:
        lines.extend(("", r.t("pc_arch_none")))
    core = inv.core_characteristic
    core_value = inv.characteristics.get(core) if core else None
    old = previous_core if previous_core and previous_core != core and previous_core in reroll else None
    offer = core_value is not None and shown is None and inv.core_pending
    view = ArchetypeStepView(r.ctx, inv.id, preview=shown, current=current, core=core,
                             missing=bool(inv.missing_characteristics), reroll=offer, core_value=core_value,
                             previous_core=old, page=page)
    rolling = hasattr(view, "roll_button")
    e = base_embed(r, "archetype", None if rolling else "tr3_arch_footer")
    if shown is not None:
        from cocbot.mechanics.arrangement import live_rolls
        lines += ["", f"**{shown.name}** (p. {shown.page})"]
        if any(candidate != core for candidate in shown.core) and live_rolls(inv):
            lines.append("⚠️ " + r.t("arr_core_loss"))
        if len(shown.core) == 1:
            core_text = r.t("pc_core_one", core=shown.core[0], formula=generation.CORE_FORMULA)
        else:
            core_text = r.t("pc_core_two", options=creation_display.joined("pc_or", shown.core),
                            formula=generation.CORE_FORMULA)
        e.add_field(name=r.t("pc_f_core"), value=limits.fit(core_text, limits.FIELD_VALUE, separators=()), inline=False)
        e.add_field(name=r.t("pc_f_arch_skills", points=shown.bonus_points)[:256],
                    value=limits.fit(_skill_list(r, shown.skills), limits.FIELD_VALUE), inline=False)
        n = talents_number(inv, r.svc.conn)          # the number THIS draft takes (campaign's or own)
        rule = [talent_rule_text(n, r.lang)]
        required = pulp_rules.required_talents(shown, n)
        if required:            # talent names are English-only data, said once
            rule.append(creation_display.once("pc_talent_required", r.lang, list=_talent_names(required)))
        if shown.recommended_talents and n >= 1:      # no recommendation when the hero takes none
            rule.append(creation_display.once("pc_talent_recommended", r.lang, list=_talent_names(shown.recommended_talents)))
        e.add_field(name=r.t("pc_f_talent_rule"), value=limits.fit(" ".join(rule), limits.FIELD_VALUE, separators=()), inline=False)
        if shown.traits:                # the suggested traits, names only (English data, said once)
            e.add_field(name=r.t("sw_o_f_traits"), value=limits.fit(", ".join(shown.traits), limits.FIELD_VALUE), inline=False)
        if shown.suggested_occupations:
            e.add_field(name=r.t("pc_f_suggested"), value=limits.fit(", ".join(shown.suggested_occupations), limits.FIELD_VALUE),
                        inline=False)
        if shown.special:
            e.add_field(name=r.t("pc_f_special"), value=limits.fit(shown.special, limits.FIELD_VALUE, separators=()), inline=False)
    elif offer:
        lines += ["", r.t("pc_arch_reroll_prompt", core=core, value=core_value, formula=generation.CORE_FORMULA)]
        if old:
            lines.append(r.t("pc_arch_reroll_old", old=old, value=inv.characteristics.get(old),
                             formula=generation.formulas(inv.ruleset)[old]))
    elif current is None or not core:
        lines += ["", r.t("pc_next_choose_arch")]
    elif rolling:
        lines += ["", r.t("pc_next_chars")]
    else:
        lines += ["", r.t("pc_next_talents")]
    e.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
    return e, view


def talents_step(r: StepContext, window=0, ticks=()) -> Tuple[discord.Embed, "TalentsStepView"]:
    from apps.discord_bot.creation.pulp_creation_views import TalentsStepView
    e = base_embed(r, "talents")
    inv = r.inv
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    n = talents_number(inv, r.svc.conn)
    chosen = hero_creation.creation_talents(r.svc.conn, inv.id)
    # The campaign's talent count binds the draft.
    bound = talents_bound(r.svc.conn, inv)
    errors, warnings = pulp_rules.talent_problems(chosen, arch, n, bound)
    view = TalentsStepView(r.ctx, inv.id, chosen, n, held=inv.talents, window=window, revision=inv.rev, ticks=ticks)
    view.step_title = e.title
    view.unfinished = bool(errors or view.selection.dirty or len(chosen) > n)
    lines = list(view.selection.lines)
    if not bound and view.selection.over and not view.selection.dirty:
        # This count is allowed at Finish. Only a new selection would need correcting.
        correction = r.t("ticks_over", count=len(chosen) - n, most=n)
        lines = [line for line in lines if line != correction]
    if not n:
        lines.insert(0, r.t("ha_tal_intro_0"))
    elif view.open and not view.selection.dirty:
        lines.append(r.t("tal_more_needed" if chosen else "tal_still", n=view.open,
                         page=r.lbl("tal_back" if window else "tal_more", 80)))
    if removed := view.removal(view.selection.values["talents"]):
        lines.append(removed)
    if r.svc.occupation_of(inv) is not None:          # the balance block, once there are budgets
        lines[:0] = [creation_display.balance(r), ""]
    required = pulp_rules.required_talents(arch, n)          # the creation check's own rule
    if required:            # talent names are English-only data, said once
        lines.append(creation_display.once("pc_talent_required", r.lang, list=_talent_names(required)))
    if arch is not None and arch.recommended_talents and n >= 1:      # none when the hero takes none
        lines.append(creation_display.once("pc_talent_recommended", r.lang, list=_talent_names(arch.recommended_talents)))
    if picked := view.selection.values["talents"]:
        lines.append("")
        line_lang = "en" if r.lang == "both" else r.lang      # English data: no doubled lines
        held = {str(k): k for k in inv.talents}              # each with its choice ("Fast Load: Handgun")
        for k in picked:
            t = pulp_data.talent(k)
            lines.append("• " + render("pc_tal_line", line_lang, name=talent_display(held.get(k, k)) if t else k,
                                       summary=t.summary if t else ""))

    if view.selection.dirty:
        e.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
        return e, view
    # The tick summary already explains the count. Keep independent findings on the saved set.
    errors = [m for m in errors if m.code not in ("talents_too_few", "u1_talents_too_few_1", "sw_o_talents_over")]
    if errors or warnings:
        lines += ["", r.t("pc_tal_problems")]
        for m in errors:
            lines.append("❌ " + r.t(m.code, **m.params))
        lines += [f"• {r.t(m.code, **m.params)}" for m in warnings]
    decided = creation_rules(r.svc.conn, inv)          # the campaign's number, when it decides it
    if decided.talents is None:
        lines += ["", r.t(creation_display.counted("pc_tal_setting", n), n=n)]
    e.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
    return e, view
