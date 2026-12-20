"""Text for roll results, Luck prompts and `/rolls` (no Discord dependency)."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from cocbot.i18n import Msg, render
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import luck_prompt_lines
from cocbot.rolls.combined import dice_line, numbers, shown_numbers, subjects
from cocbot.rolls.rules import NO_IMPROVEMENT_SKILLS, LuckOption
from cocbot.rolls.service import LuckStatus, Roll, RollEvent


def difficulty_name(difficulty: str, lang: str) -> str:
    if difficulty.startswith("aug_"):           # fix FX15C, C-5: a Luck option of an augmented use (cocbot.pulp.augment)
        return render(f"fx15c_luck_{difficulty}", lang)
    return render(f"diff_{difficulty}", lang)


def level_name(level, lang: str) -> str:
    return render(f"lvl_{level.name}", lang)


def dodge_lines(roll: Roll, lang: str, *, typed_dodge: bool = False) -> List[str]:
    """Pulp p. 71. Use Dodge's own dice and the saved rules, even on a combined check or a repost."""
    from cocbot.mechanics.checks import SuccessLevel
    if roll.rules.ruleset != PULP:
        return []
    if typed_dodge or (roll.subject_kind == "skill" and roll.subject_key == "dodge"):
        level = roll.natural_level
    elif roll.combined and roll.combined.kind == "skill" and roll.combined.key == "dodge":
        from cocbot.rolls.combined import natural_levels
        level = natural_levels(roll)[1]
    else:
        return []
    if level not in (SuccessLevel.CRITICAL, SuccessLevel.FUMBLE):
        return []
    key = "fx17b3_dodge_bonus" if level == SuccessLevel.CRITICAL else "fx17b3_dodge_penalty"
    return [render(key, lang, who=roll.investigator_name or Msg("fx17b3_npc"))]


def casting_failure(roll):
    # The command records a Hard POW check, not what the player intended it for.
    return (roll.rules.ruleset == PULP and roll.attempt == "pushed" and not roll.met
            and roll.subject_key == "POW" and roll.difficulty == "hard" and not roll.combined)


def result_lines(roll: Roll, lang: str) -> List[str]:
    """Lines added under the dice: Luck spent (if any) and whether the required difficulty was met."""
    lines: List[str] = []
    if roll.subject_kind == "characteristic" and roll.subject_key == "SAN" and not roll.met:
        lines.append(render("rs3_involuntary", lang))
    if roll.bonus_penalty and roll.subject_kind == "characteristic" and roll.subject_key == "LUCK":
        lines.append(render("roll_no_bp_dice", lang))
    if roll.headline != roll.effective_level and getattr(roll, "combined", None) is None:   # b16 R: its own lines
        # headed as a failure: the level rolled, underneath
        # lane Un-c: the level per language, so a bilingual line carries each once
        lines.append(render("roll_rolled_level", lang, level={c: level_name(roll.effective_level, c) for c in ("en", "zh")}))
    if roll.luck_spent:
        from cocbot.rolls.combined import shown_level       # batch 16 R: a combined roll's verdict
        lines.append(render("roll_luck_line", lang, cost=roll.luck_spent, natural=shown_numbers(roll, True),
                            effective=shown_numbers(roll), level=level_name(shown_level(roll), lang)))
        natural_level = roll.natural_level
        if getattr(roll, "combined", None) is not None:
            from cocbot.rolls.combined import natural_verdict
            natural_level = natural_verdict(roll)
        lines.append(render("roll_luck_note", lang, natural=shown_numbers(roll, True),
                            level=level_name(natural_level, lang)))
    if roll.attempt == "pushed":                            # lane Pp
        lines.append(render("push_pushed_line", lang, id=roll.parent_roll_id))
    if roll.difficulty != "regular" or roll.luck_spent:
        verdict = render("roll_met" if roll.met else "roll_not_met", lang)
        lines.append(render("roll_required", lang, difficulty=difficulty_name(roll.difficulty, lang),
                            verdict=verdict))
    if roll.attempt == "pushed" and not roll.met:
        lines.append(render("push_failed_keeper", lang))
        if casting_failure(roll):
            lines.append(render("fx18z_cast", lang))
    if roll.pushed_by:
        lines.append(render("push_first_line", lang, id=roll.pushed_by))
    if roll.opposed_by:                                     # lane Po
        lines.append(render("po_answered_line", lang, id=roll.opposed_by))
    return lines + dodge_lines(roll, lang)


def option_label(option: LuckOption, luck: int, lang: str, combined=None) -> str:
    effective = (" / ".join(f"{n:02d}" for n in numbers(combined, option.cost)) if combined
                 else f"{option.effective:02d}")
    return render("luck_option", lang, level=level_name(option.level, lang), cost=option.cost,
                  effective=effective, after=luck - option.cost)


def luck_prompt(status: LuckStatus, lang: str, campaign_name: Optional[str]) -> str:
    roll = status.roll
    versus = getattr(status, "versus", None)        # fix run FX14L, FL-7: Insane language prices against 75
    lines = [render("luck_prompt", lang, id=roll.id, subject=roll.subject_label, natural=f"{roll.natural:02d}",
                    target=roll.target if versus is None else versus, luck=status.current_luck)]
    combined = getattr(status, "combined", None)
    if combined is not None:
        first, second = subjects(roll)
        lines = [render("fx17d_luck", lang, id=roll.id, first=first, second=second, luck=status.current_luck),
                 render(f"b16r_luck_{combined.mode}", lang)]
    elif versus is not None and versus != roll.target:
        lines.append(render("fx14l_luck_versus", lang, versus=versus, target=roll.target))
    augmented = getattr(status, "augmented", None)      # fix FX15C, C-5
    if augmented is not None:
        lines.append(render("fx15c_luck_aug", lang, fifth=augmented[0], mythos=augmented[1]))
    lines += [f"• {option_label(o, status.current_luck or 0, lang, roll if combined else None)}" for o in status.options]
    lines += luck_prompt_lines(roll, lang)          # Pulp: improvement rule, per-roll cap
    if roll.luck_scope == "campaign" and campaign_name:
        lines.append(render("luck_campaign_note", lang, campaign=campaign_name))
    else:
        lines.append(render("luck_personal_note", lang))
    return "\n".join(lines)


def recent_line(roll: Roll, lang: str, campaign_names: Optional[dict] = None, verdict_note: Optional[str] = None) -> str:
    """``verdict_note`` (fx12b, cocbot.combat.combat_verdict): a malfunction, or a volley that needed a critical, is
    listed as a miss whatever level the dice reached."""
    stamp = roll.created_at[5:16].replace("T", " ")
    who = f" · {roll.investigator_name}" if roll.investigator_name else ""
    diff = f" ({difficulty_name(roll.difficulty, lang)})" if roll.difficulty != "regular" else ""
    result = shown_numbers(roll, True)
    if roll.luck_spent:
        result += f" → {shown_numbers(roll)} 🍀{roll.luck_spent}"
    verdict = "✅" if roll.met and not verdict_note else "❌"
    level = level_name(roll.headline, lang)
    from cocbot.rolls.combined import shown_level       # fix FX16 B-4: a combined roll's verdict, as its post says
    if roll.headline != shown_level(roll):
        level += f" ({level_name(shown_level(roll), lang)})"
    if verdict_note:
        level = render(f"fx12b_rolls_{verdict_note}", lang, level=level_name(roll.effective_level, lang))
    tags = []
    if roll.private:
        tags.append(render("rolls_private", lang))
    if roll.replaces:                       # lane T2: a talent applied after a roll writes a new roll
        tags.append(render("rolls_replaces_tag", lang, id=roll.replaces))
    if roll.replaced_by:
        tags.append(render("rolls_replaced_tag", lang, id=roll.replaced_by))
    if roll.attempt == "pushed":            # lane Pp
        tags.append(render("rolls_pushed_tag", lang, id=roll.parent_roll_id))
    if roll.pushed_by:
        tags.append(render("rolls_pushed_by_tag", lang, id=roll.pushed_by))
    from cocbot.rolls.combined import tag as combined_tag
    subject = f"{roll.subject_label} {roll.target}"
    tag = combined_tag(roll, lang)
    if tag:
        from cocbot.rolls.combined import first_name
        subject = f"{first_name(roll)} {roll.target} {tag}"
    if roll.opposed_of is not None:         # lane Po
        tags.append(render("rolls_opposes_tag", lang, id=roll.opposed_of) if roll.opposed_of != roll.id
                    else render("rolls_opposed_by_tag", lang, id=roll.opposed_by) if roll.opposed_by
                    else render("rolls_opposed_tag", lang))
    if roll.campaign_id and campaign_names and roll.campaign_id in campaign_names:
        tags.append(campaign_names[roll.campaign_id])
    tail = f" · {' · '.join(tags)}" if tags else ""
    return (f"`#{roll.id}` {stamp}{who} · {subject}{diff} · {result} · "
            f"{level} {verdict}{tail}")


def improvement_line(roll, lang, opposed_earns=None, verdict_note=None):
    """One explanation on the check itself and in /rolls."""
    c = roll.combined
    # lane T5, Y4: the reason is rendered per language inside the line, so bilingual mode says it once
    params: dict = {}
    line_lang = lang
    if roll.improvement_eligible and opposed_earns is False:     # lane B3: lost, an impasse, or not answered
        code = "b3_improvement_opposed_failure" if roll.rules.improvement_on == "failure" \
            else "b3_improvement_opposed"
    elif roll.improvement_eligible and verdict_note == "malfunction":
        code = "fx13c_improvement_malf"
    elif roll.improvement_eligible:
        code = "rolls_improvement_yes"
    elif roll.replaced_by:                                   # lane T2: the talent rows decide these two
        code, params = "rt_improvement_replaced", {"id": roll.replaced_by}
    elif roll.no_improvement_talent and (not c or c.declared != 2):
        from cocbot.ui.pulp_text import data_lang, tag, talent_display
        code = "rt_improvement_talent"
        params = {"tag": tag("auto"), "talent": talent_display(roll.no_improvement_talent)}
        line_lang = data_lang(lang)
    elif roll.subject_key in NO_IMPROVEMENT_SKILLS:          # KRB p. 94 (rolls.rules decides; this names why)
        code = "rolls_improvement_never"
    elif roll.bonus_penalty > 0 and roll.natural_met:
        code = "rolls_improvement_bonus"
    elif roll.rules.improvement_on == "failure" and roll.natural_met:     # lane B3: the house rule
        code = "b3_improvement_house"
    elif roll.luck_spent and roll.rules.ruleset == PULP:     # docs/PULP.md 2.8: any Luck spent
        code = "pp_improvement_no_luck"
    elif roll.luck_spent:                                    # batch 16 P1-7: any Luck spent (KRB p. 99)
        code = "b16p1_improvement_no_luck"
    else:
        code = "rolls_improvement_no"
    imp = {c: render(code, c, **params) for c in ("en", "zh")}
    return render("rolls_improvement", line_lang, status=imp)


def detail_fields(roll: Roll, events: Sequence[RollEvent], status: Optional[LuckStatus], lang: str,
                  campaign_name: Optional[str], opposed_earns: Optional[bool] = None,
                  verdict_note: Optional[str] = None) -> List[Tuple[str, str]]:
    """``opposed_earns``: on an opposed roll, whether the comparison lets this side earn the check
    (cocbot.rolls.improvement.opposed_earns); None for any other roll. ``verdict_note`` (fx13c): as recent_line's;
    a malfunction earns no check (the gun did not fire), as the Tick button already refuses."""
    d = roll.dice
    c = getattr(roll, "combined", None)
    if c is not None:
        dice_text = dice_line(roll, lang)
    elif roll.bonus_penalty:
        mode = render("rolls_bonus" if roll.bonus_penalty > 0 else "rolls_penalty", lang)
        dice_text = render("rolls_bp", lang, mode=mode, count=abs(roll.bonus_penalty),
                           candidates=", ".join(f"{c:02d}" for c in d.get("candidates", [])), ones=d.get("ones"))
    else:
        dice_text = f"{roll.natural:02d}"
    natural = roll.natural_level
    if getattr(roll, "combined", None) is not None:     # fix FX16 B-4: the verdict of the dice as rolled
        from cocbot.rolls.combined import natural_verdict
        natural = natural_verdict(roll)
    dice_text += f" → {level_name(natural, lang)}"
    context = [campaign_name or render("rolls_personal", lang)]
    if roll.rules_version:
        context.append(f"rules v{roll.rules_version}")
    context.append(render("rolls_private" if roll.private else "rolls_public", lang))
    context.append(roll.created_at[:19].replace("T", " ") + " UTC")
    changes = [render("roll_luck_line", lang, cost=e.luck_before - e.luck_after,
                      natural=shown_numbers(roll, True) if c else f"{e.old_effective:02d}",
                      effective=shown_numbers(roll) if c else f"{e.new_effective:02d}", level=render(f"lvl_{e.new_level}", lang))
               + f" · {e.created_at[11:19]}" for e in events] or [render("rolls_none", lang)]
    fields = [(render("rolls_dice", lang), dice_text), (render("rolls_context", lang), " · ".join(context)),
              (render("rolls_changes", lang), "\n".join(changes))]
    from cocbot.rolls.combined import lines as combined_lines
    if getattr(roll, "combined", None) is not None:      # batch 16 R: the same verdict the post shows
        fields.append(("🎯", "\n".join(combined_lines(roll, lang))))
    if roll.subject_kind == "skill":
        fields.append(("📈", improvement_line(roll, lang, opposed_earns, verdict_note)))
    if c is not None and c.kind == "skill":     # batch 16 R: the second skill, by its own result (fix FX16 B-4: whatever
        from cocbot.rolls.combined import natural_levels, second_earns      # the first subject is; Luck said as Luck)
        from cocbot.rolls.rules import meets
        code = ("b16r_second_tick_yes" if second_earns(roll) else
                "fx16b_second_tick_luck" if roll.luck_spent and meets(natural_levels(roll)[1], roll.difficulty)
                else "b16r_second_tick_no")
        fields.append(("📈", render(code, lang, skill=c.label)))
    if status is not None:
        code = "rolls_luck_available" if status.eligible else status.reason      # fix Z: each language its own
        state = {c: render(code, c) for c in ("en", "zh")}
        fields.append(("🍀", render("rolls_luck_status", lang, status=state)))
    return [(n[:256], v[:1024]) for n, v in fields]
