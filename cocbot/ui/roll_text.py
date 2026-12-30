"""Text for roll results, Luck prompts and `/rolls` (no Discord dependency)."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from cocbot.rolls.outcome import outcome
from engine.text import limits
from engine.text.i18n import Msg, localized_names, render, timestamp
from cocbot.rulesets import PULP
from cocbot.ui.luck_text import luck_prompt_lines
from cocbot.ui.talent_text import tag, talent_display
from engine.text.post_text import data_lang
from cocbot.rolls.combined import (dice_line, numbers, shown_numbers, subjects, tag as combined_tag, first_name,
                                   lines as combined_lines, second_earns)
from cocbot.rolls.rules import NO_IMPROVEMENT_SKILLS, LuckOption
from cocbot.rolls.service import LuckStatus, Roll, RollEvent
from cocbot.mechanics.checks import SuccessLevel


def difficulty_name(difficulty: str, lang: str) -> str:
    if difficulty.startswith("aug_"):           # a Luck option of an augmented use (cocbot.pulp.augment)
        return render(f"fx15c_luck_{difficulty}", lang)
    return render(f"diff_{difficulty}", lang)


def level_name(level, lang: str) -> str:
    return render(f"lvl_{level.name}", lang)


def dodge_lines(roll: Roll, lang: str, *, typed_dodge: bool = False) -> List[str]:
    """Pulp p. 71. Use Dodge's own dice and the saved rules, even on a combined check or a repost."""
    if roll.rules.ruleset != PULP:
        return []
    if typed_dodge or (roll.subject_kind == "skill" and roll.subject_key == "dodge"):
        level = outcome(roll).subjects[0].natural
    elif roll.combined and roll.combined.kind == "skill" and roll.combined.key == "dodge":
        level = outcome(roll).subjects[1].natural
    else:
        return []
    if level not in (SuccessLevel.CRITICAL, SuccessLevel.FUMBLE):
        return []
    key = "fx17b3_dodge_bonus" if level == SuccessLevel.CRITICAL else "fx17b3_dodge_penalty"
    return [render(key, lang, who=roll.investigator_name or Msg("fx17b3_npc"))]


def casting_failure(roll):
    # The command records a Hard POW check, not what the player intended it for.
    return (roll.rules.ruleset == PULP and roll.attempt == "pushed" and not outcome(roll).passed
            and roll.subject_key == "POW" and roll.difficulty == "hard" and not roll.combined)


def actor_name(roll, display_name: str) -> str:
    name = roll.investigator_name
    return f"{name} · {display_name}" if name and name != display_name else display_name


def result_lines(roll: Roll, lang: str, *, keeper=True) -> List[str]:
    """Lines added under the dice: Luck spent (if any) and whether the required difficulty was met."""
    lines: List[str] = []
    result = outcome(roll)
    if keeper and roll.subject_kind == "characteristic" and roll.subject_key == "SAN" and not result.passed:
        lines.append(render("rs3_involuntary", lang))
    if roll.dice.get("capped"):
        lines.append(render("fx18w_cap", lang))
    if (not roll.combined and result.level != result.rolled
            and not (roll.context.augmentation or result.malfunction or result.critical_miss)):
        lines.append(render("roll_rolled_level", lang, level={c: level_name(result.rolled, c) for c in ("en", "zh")}))
    if roll.luck_spent:
        lines.append(render("roll_luck_line", lang, cost=roll.luck_spent, natural=shown_numbers(roll, True),
                            effective=shown_numbers(roll), level=level_name(result.rolled, lang)))
    if roll.attempt == "pushed":
        lines.append(render("push_pushed_line", lang, id=roll.related[roll.parent_roll_id]))
    if roll.difficulty != "regular" or roll.luck_spent:
        verdict = render("fx17b2_pending" if result.waiting else "roll_met" if result.passed else "roll_not_met", lang)
        lines.append(render("roll_required", lang, difficulty=difficulty_name(roll.difficulty, lang),
                            verdict=verdict))
    if roll.attempt == "pushed" and not result.passed:
        lines.append(render("push_failed_keeper", lang))
        if casting_failure(roll):
            lines.append(render("fx18z_cast", lang))
    if roll.pushed_by:
        lines.append(render("push_first_line", lang, id=roll.related[roll.pushed_by]))
    return lines + dodge_lines(roll, lang)


def option_label(option: LuckOption, luck: int, lang: str, combined=None) -> str:
    effective = (" / ".join(f"{n:02d}" for n in numbers(combined, option.cost)) if combined
                 else f"{option.effective:02d}")
    return render("luck_option", lang, level=level_name(option.level, lang), cost=option.cost,
                  effective=effective, after=luck - option.cost)


def luck_prompt(status: LuckStatus, lang: str, campaign_name: Optional[str]) -> str:
    roll = status.roll
    versus = getattr(status, "versus", None)        # Insane language prices against 75
    lines = [render("luck_prompt", lang, id=roll.shown, subject=roll.subject_label, natural=f"{roll.natural:02d}",
                    target=roll.target if versus is None else versus, luck=status.current_luck)]
    combined = getattr(status, "combined", None)
    if combined is not None:
        first, second = subjects(roll)
        lines = [render("fx17d_luck", lang, id=roll.shown, first=first, second=second, luck=status.current_luck),
                 render(f"b16r_luck_{combined.mode}", lang)]
    elif versus is not None and versus != roll.target:
        lines.append(render("fx14l_luck_versus", lang, versus=versus, target=roll.target))
    augmented = getattr(status, "augmented", None)
    if augmented is not None:
        lines.append(render("fx15c_luck_aug", lang, fifth=augmented[0], mythos=augmented[1]))
    lines += [f"• {option_label(o, status.current_luck or 0, lang, roll if combined else None)}" for o in status.options]
    lines += luck_prompt_lines(roll, lang)          # Pulp: improvement rule, per-roll cap
    if roll.luck_scope == "campaign" and campaign_name:
        lines.append(render("luck_campaign_note", lang, campaign=campaign_name))
    else:
        lines.append(render("luck_personal_note", lang))
    return "\n".join(lines)


def recent_line(roll: Roll, lang: str, campaign_names: Optional[dict] = None, *, time_style: str = "R") -> str:
    """Show the final verdict, with a separate dice grade for a missed difficulty."""
    stamp = timestamp(roll.created_at, time_style)
    who = f" · {roll.investigator_name}" if roll.investigator_name else ""
    diff = f" ({difficulty_name(roll.difficulty, lang)})" if roll.difficulty != "regular" else ""
    result = shown_numbers(roll, True)
    if roll.luck_spent:
        result += f" → {shown_numbers(roll)} 🍀{roll.luck_spent}"
    final = outcome(roll)
    verdict = " ✅" if final.passed else " ❌"
    level = level_name(final.level, lang)
    if final.waiting:
        level, verdict = render("fx17b2_pending", lang), ""
    elif final.malfunction or final.critical_miss:
        key = "fx12b_rolls_malfunction" if final.malfunction else "fx12b_rolls_critical_miss"
        level = render(key, lang, level=level_name(final.rolled, lang))
    elif final.level != final.rolled and not roll.context.augmentation:
        level += f" ({level_name(final.rolled, lang)})"
    tags = []
    if roll.private:
        tags.append(render("rolls_private", lang))
    if roll.replaces:                       # a talent applied after a roll writes a new roll
        tags.append(render("rolls_replaces_tag", lang, id=roll.related[roll.replaces]))
    if roll.replaced_by:
        tags.append(render("rolls_replaced_tag", lang, id=roll.related[roll.replaced_by]))
    if roll.attempt == "pushed":
        tags.append(render("rolls_pushed_tag", lang, id=roll.related[roll.parent_roll_id]))
    if roll.pushed_by:
        tags.append(render("rolls_pushed_by_tag", lang, id=roll.related[roll.pushed_by]))
    subject = f"{roll.subject_label} {roll.target}"
    tag = combined_tag(roll, lang)
    if tag:
        subject = f"{first_name(roll)} {roll.target} {tag}"
    if roll.opposed_of is not None:
        tags.append(render("rolls_opposes_tag", lang, id=roll.related[roll.opposed_of]) if roll.opposed_of != roll.id
                    else render("rolls_opposed_by_tag", lang, id=roll.related[roll.opposed_by]) if roll.opposed_by
                    else render("rolls_opposed_tag", lang))
    if roll.campaign_id and campaign_names and roll.campaign_id in campaign_names:
        tags.append(campaign_names[roll.campaign_id])
    tail = f" · {' · '.join(tags)}" if tags else ""
    return (f"`#{roll.shown}` {stamp}{who} · {subject}{diff} · {result} · "
            f"{level}{verdict}{tail}")


def tick_instructions(conn, roll, lang):
    from cocbot.rolls import improvement as imp
    if roll.replaced_by:
        return []
    return [tick_status(conn, roll, key, lang) for key in imp.outstanding(conn, roll)]


def tick_status(conn, roll, key, lang, *, offered=False):
    from cocbot.rolls import improvement as imp
    if conn is None:
        return None
    if key not in imp.tick_keys(conn, roll):
        if status := imp.draft_tick(conn, roll, key, history=True):
            return render("rolls_improvement", lang, localized_names(conn), status=status)
        return None
    if imp.before_phase(conn, roll) or imp.developed(conn, roll.id):
        code = "tick_phase_over"
    elif imp.is_ticked(conn, roll.investigator_id, key):
        code = "tick_earned_marked"
    elif key not in imp.outstanding(conn, roll):
        return None
    else:
        code = "tick_earned_late" if not offered and imp.expired(roll) else "tick_earned_open"
    return render("rolls_improvement", lang, status=imp.tick_message(conn, roll, key, code))


def improvement_line(roll, lang, opposed_earns=None, *, conn=None):
    """One explanation on the check itself and in /rolls."""
    c = roll.combined
    # the reason is rendered per language inside the line, so bilingual mode says it once
    params: dict = {}
    line_lang = lang
    if roll.improvement_eligible and opposed_earns is False:     # lost, an impasse, or not answered
        code = "b3_improvement_opposed_failure" if roll.rules.improvement_on == "failure" \
            else "b3_improvement_opposed"
    elif roll.improvement_eligible and outcome(roll).malfunction:
        code = "fx13c_improvement_malf"
    elif roll.improvement_eligible:
        if status := tick_status(conn, roll, roll.subject_key, lang):
            return status
        code = "rolls_improvement_yes"
    elif roll.replaced_by:                                   # the talent rows decide these two
        code, params = "rt_improvement_replaced", {"id": roll.related[roll.replaced_by]}
    elif roll.no_improvement_talent and (not c or c.declared != 2):
        code = "rt_improvement_talent"
        params = {"tag": tag("auto"), "talent": talent_display(roll.no_improvement_talent)}
        line_lang = data_lang(lang)
    elif roll.subject_key in NO_IMPROVEMENT_SKILLS:          # KRB p. 94 (rolls.rules decides; this names why)
        code = "rolls_improvement_never"
    elif roll.bonus_penalty > 0 and outcome(roll).subjects[0].natural_passed:
        code = "rolls_improvement_bonus"
    elif roll.rules.improvement_on == "failure" and outcome(roll).subjects[0].natural_passed:     # the house rule
        code = "b3_improvement_house"
    elif roll.luck_spent and roll.rules.ruleset == PULP:     # docs/PULP.md 2.8: any Luck spent
        code = "pp_improvement_no_luck"
    elif roll.luck_spent:                                    # any Luck spent (KRB p. 99)
        code = "b16p1_improvement_no_luck"
    else:
        code = "rolls_improvement_no"
    imp = {c: render(code, c, **params) for c in ("en", "zh")}
    return render("rolls_improvement", line_lang, status=imp)


def detail_fields(roll: Roll, events: Sequence[RollEvent], status: Optional[LuckStatus], lang: str,
                  campaign_name: Optional[str], opposed_earns: Optional[bool] = None, *, conn=None) -> List[Tuple[str, str]]:
    """Include the comparison's tick decision when this is an opposed side."""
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
    natural = outcome(roll).natural
    dice_text += f" → {level_name(natural, lang)}"
    context = [campaign_name or render("rolls_personal", lang)]
    if roll.rules_version:
        context.append(f"rules v{roll.rules_version}")
    context.append(render("rolls_private" if roll.private else "rolls_public", lang))
    context.append(timestamp(roll.created_at, "T"))  # date above, seconds here
    changes = [render("roll_luck_line", lang, cost=e.luck_before - e.luck_after,
                      natural=shown_numbers(roll, True) if c else f"{e.old_effective:02d}",
                      effective=shown_numbers(roll) if c else f"{e.new_effective:02d}", level=render(f"lvl_{e.new_level}", lang))
               + f" · {timestamp(e.created_at, 'T')}" for e in events] or [render("rolls_none", lang)]
    fields = [(render("rolls_dice", lang), dice_text), (render("rolls_context", lang), " · ".join(context)),
              (render("rolls_changes", lang), "\n".join(changes))]
    if getattr(roll, "combined", None) is not None:      # the same verdict the post shows
        fields.append(("🎯", "\n".join(combined_lines(roll, lang))))
    if roll.subject_kind == "skill" and not (roll.opposed_of == roll.id and roll.opposed_by is None):
        fields.append(("📈", improvement_line(roll, lang, opposed_earns, conn=conn)))
    if c is not None and c.kind == "skill":
        code = ("b16r_second_tick_yes" if second_earns(roll) else
                "fx16b_second_tick_luck" if roll.luck_spent and outcome(roll).subjects[1].natural_passed
                else "b16r_second_tick_no")
        second = tick_status(conn, roll, c.key, lang) if second_earns(roll) else None
        fields.append(("📈", f"{c.label} · {second}" if second else render(code, lang, skill=c.label)))
    if status is not None:
        code = "rolls_luck_available" if status.eligible else status.reason      # each language its own
        state = {c: render(code, c) for c in ("en", "zh")}
        fields.append(("🍀", render("rolls_luck_status", lang, status=state)))
    return [(limits.fit(n, limits.FIELD_NAME, separators=()), limits.fit(v, limits.FIELD_VALUE, separators=()))
            for n, v in fields]
