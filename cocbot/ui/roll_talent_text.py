"""Talent dice, effect choices and recorded talent parts for /check and /rolls."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from cocbot.campaigns.rules import CampaignRules
from engine.text.i18n import label, render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from engine.text.post_text import data_lang
from cocbot.ui.talent_text import (
    _both, _difficulty, _how, keeper_applies, manual_part_lines, part_name, tag, talent_display, who_line,
)


# --- /check (plan.md decision; docs/PULP.md 1.8) --------------------------------------------

def check_talents(rules: CampaignRules, target) -> Tuple[int, Tuple[str, ...], Tuple[str, ...]]:
    """Talent dice for a /check target: rules.check_modifiers for the rolling hero, only while
    the Pulp ruleset is in force for the roll (no hero or a standard 7e profile: nothing)."""
    inv = getattr(target, "investigator", None)
    if inv is None or rules.ruleset != PULP:
        return 0, (), ()
    return R.check_modifiers(inv.talents, target.kind, target.key, getattr(target, "alias", ""))


def _auto_die_lines(dl: str, added: Sequence[str], not_added: Sequence[Tuple[str, object]],
                    capped_at: Optional[int]) -> List[str]:
    """The automatic talent die: one line naming the talents that added it; or, not added, one line at the
    bonus-dice limit or one line per part when the player turned talent dice off."""
    lines: List[str] = []
    if added:
        lines.append(render("pp_check_die_auto", dl, tag=tag("auto"),
                            talents=", ".join(talent_display(k) for k in dict.fromkeys(added))))
    if not_added:
        if capped_at is not None:
            names = ", ".join(talent_display(k) for k in dict.fromkeys(k for k, _ in not_added))
            lines.append(render("pp_check_die_capped", dl, tag=tag("manual"), talents=names, max=capped_at))
        else:
            for k, part in not_added:
                lines.append(render("pp_check_die_off", dl, tag=tag("manual"), talent=talent_display(k),
                                    text=getattr(part, "text", "")))
    return lines


def talent_check_lines(talent_keys: Sequence[str], subject_kind: str, subject_key: Optional[str], lang: str, *,
                       dice_on: bool = True, capped_at: Optional[int] = None, failed: bool = False,
                       alias: str = "", campaign: bool = False) -> List[str]:
    """The talent lines of one /check before anything is recorded, every one tagged: the automatic die (added;
    not added because the player turned talent dice off; not added at the bonus-dice limit), then one
    manual line per manual part on this subject, pulp and insane, each with its failure consequence. The
    roll message itself is built from the recorded rows by ``roll_talent_lines`` with the same pieces."""
    auto, manual = R.check_parts(talent_keys, subject_kind, subject_key, alias)
    dl = data_lang(lang)
    pairs = [(h.talent, h.part) for h in auto]
    if not dice_on:
        lines = _auto_die_lines(dl, (), pairs, None)
    elif capped_at is not None:
        lines = _auto_die_lines(dl, (), pairs, capped_at)
    else:
        lines = _auto_die_lines(dl, [k for k, _ in pairs], (), None)
    for h in manual:
        lines.extend(manual_part_lines(h.talent, h.part, lang, failed=failed, on_check=True, campaign=campaign))
    return lines


def roll_talent_lines(display, roll, lang: str, bout_done: bool = False, consequence_line=None) -> List[str]:
    """The talent lines of a roll message, from the recorded rows: the automatic die, each declared
    part (applied by the bot; its failure consequence, for the Keeper, when the roll did not meet its required
    difficulty), each part applied after the roll (who applied it, the roll it replaces), then the held manual
    parts on the subject not used on the roll, worked out now: press its button / declare it next time / its how.
    ``display`` is a cocbot.pulp.roll_talent_service.TalentDisplay. Every line that depends on the outcome reads the roll as
    it stands now (after Luck turns a failure into a success, no failure is emphasised). ``bout_done``: the
    Keeper rolled the bout of this roll's chain, so a failed part that calls for one says it was applied."""
    from cocbot.pulp.roll_talents import consequence
    dl = data_lang(lang)
    campaign = keeper_applies(roll=roll)
    can_pay = getattr(roll, "luck_scope", "personal") != "none"   # the hero has Luck here
    rows = list(display.rows)
    auto = [t for t in rows if t.how == "auto"]
    combined = getattr(roll, "combined", None)
    if combined and any(combined.auto_keys):
        from cocbot.rolls.combined import first_name
        lines = []
        for i, (name, bp) in enumerate(((first_name(roll), roll.bonus_penalty), (combined.label, combined.bp))):
            keys = combined.auto_keys[i]
            added = combined.auto[i]
            skipped = [(t.talent_key, t.part) for t in auto if t.talent_key in keys and not t.effect]
            for line in _auto_die_lines(dl, keys if added else (), skipped, R.MAX_DICE if bp >= R.MAX_DICE else None):
                lines.append(f"{name} · {line}")
    else:
        not_added = [t for t in auto if not t.effect]
        capped = (R.MAX_DICE if not_added and display.roll_dice.get(not_added[0].roll_id, 0) >= R.MAX_DICE else None)
        lines = _auto_die_lines(dl, [t.talent_key for t in auto if t.effect],
                                [(t.talent_key, t.part) for t in not_added], capped)
    for t in rows:
        name = part_name(t.talent_key, t.part)              # a labelled part is named with its label
        effect = render(f"pp_apply_{t.effect}", dl) if t.effect else ""
        if t.how == "declared":
            if combined and combined.declared:
                from cocbot.rolls.combined import first_name
                subject = first_name(roll) if combined.declared == 1 else combined.label
                name = f"{name} · {subject}"
            part = t.part
            if t.talent_key == "insane_appearance" and not campaign:
                key = combined.key if combined and combined.declared == 2 else roll.subject_key
                if key not in part.subjects:
                    lines.append(render("fx18w_looks", lang))
            if not t.effect:      # a declared part that changes nothing on the dice (recorded only)
                lines.append(render("pp_rt_declared_none", dl, tag=tag("manual"), talent=name))
                if part is not None:          # what the table still needs: the part's text and how
                    lines.append(render("pp_part_line", dl, tag=tag("manual"), talent=name, text=" ".join(
                        b for b in (part.text, _how(t.talent_key, part, dl), who_line(part, dl, campaign)) if b)))
            else:
                lines.append(render("pp_rt_declared_luck" if t.luck_cost else "pp_rt_declared", dl, tag=tag("auto"),
                                    talent=name, effect=effect, luck=t.luck_cost))
            from cocbot.pulp.runs import run_key      # a run's end says it (cocbot.pulp.runs.lines)
            if consequence_line:
                lines.append(consequence_line)
                continue
            if getattr(roll, "pushed_by", None) or getattr(roll, "replaced_by", None):
                continue
            if part is not None and part.on_fail and not run_key(t.talent_key):
                due, versus, number = consequence(part, roll)
                if due and bout_done and part.fail_bout:
                    lines.append(render("nt_rt_bout_applied", dl, tag=tag("manual"), talent=name))
                elif due and part.fail_bout and campaign and getattr(roll, "campaign_id", None) is not None:
                    # Roll the bout below does all of it; the Keeper takes nothing by hand
                    lines.append(render("sw_s_recall_button", dl, tag=tag("manual"), talent=name,
                                        san=part.fail_san or 0))
                elif versus:                    # judged by hand against the part's own number, said so
                    lines.append(render("pp_rt_failed_versus" if due else "pp_rt_met_versus", dl, tag=tag("manual"),
                                        talent=name, versus=versus, number=f"{number:02d}",
                                        difficulty=_difficulty(roll.difficulty), text=part.on_fail))
                elif due:
                    lines.append(render("pp_rt_failed_keeper", dl, tag=tag("manual"), talent=name, text=part.on_fail))
        elif t.how == "applied":
            # a row of an earlier roll in the chain (the roll a pushed roll follows) names that roll, not this one
            lines.append(render("pp_rt_applied" if t.roll_id == roll.id else "pp_rt_applied_earlier", dl,
                                tag=tag("auto"), talent=name, effect=effect, actor=t.actor_user_id,
                                old=roll.related[t.replaces_roll_id], new=roll.related[t.roll_id]))
    buttons = {(c.talent_key, c.part_id): c.effect for c in display.buttons}
    for h in display.manual:
        if h.talent == "psychic_power" and h.part.id == "mp":
            # The cost button and its receipt replace the generic instructions on this roll.
            from cocbot.pulp.psychic import charge
            if can_pay and charge(roll) and roll.opposed_of is None:
                continue
        state = ("button" if (h.talent, h.part.id) in buttons
                 else "overflow" if (h.talent, h.part.id) in display.overflow else None)
        if h.talent == "rapid_fire" and not state:
            continue  # A single shot has no multiple-shot penalty. Keep any actual die offer.
        due, _, number = consequence(h.part, roll)     # the same decision for a part not declared
        lines.extend(manual_part_lines(h.talent, h.part, lang, failed=due, on_check=True, button=state,
                                       campaign=campaign, offered=buttons.get((h.talent, h.part.id)), can_pay=can_pay,
                                       judged=(number, roll.difficulty)))
    return lines


def apply_button_label(choice, lang: str) -> str:
    """A button's label (at most 80 characters): the talent and the effect it applies."""
    return label("rt_button", lang, 80, talent=part_name(choice.talent_key, choice.part),
                 effect={c: render(f"pp_apply_{choice.effect}", c) for c in ("en", "zh")})


def declare_choice_label(choice, lang: str) -> str:
    """A ``/check declare:`` autocomplete entry (at most 100 characters): talent, effect, and its Luck cost or that
    it is said before the roll."""
    part = choice.part
    extra = ""
    if part is not None and part.luck:
        extra = render("rt_choice_luck", lang, luck=part.luck)
    elif part is not None and part.declare:
        extra = render("rt_choice_declare", lang)
    if getattr(choice, "keeper", False):          # one entry, the Keeper picks the effect
        return label("tk_choice_keeper", lang, 100, talent=part_name(choice.talent_key, part))
    effect = f"pp_apply_{choice.effect}" if choice.effect else "rt_effect_declared_none"
    return label("rt_choice", lang, 100, talent=part_name(choice.talent_key, part),
                 effect={c: render(effect, c) for c in ("en", "zh")}, extra=extra)


def row_mode(t) -> str:
    """The tag of a recorded talent row, as the roll message tags it: the bot acted (an automatic die
    added, a declared or applied effect) or the table does (an automatic die not added, a declared part the bot only
    records)."""
    return "auto" if t.effect else "manual"


def roll_talent_field(rows, roll, lang: str, shown) -> Optional[str]:
    """/rolls detail: each talent row of the roll's chain (its tag, how, talent and part, effect, Luck
    paid), then the link to the roll it replaces or the roll that replaced it. None when there is nothing to say.
    every row is tagged like every other surface, and a row carries English-only data (the talent's
    name), so bilingual mode shows it once, in English, as the roll message does (``data_lang``)."""
    dl = data_lang(lang)
    lines = []
    for t in rows:
        effect = (_both(f"pp_apply_{t.effect}") if t.effect
                  else _both("rt_effect_declared_none" if t.how == "declared" else "rt_effect_none"))
        luck = _both("rt_row_luck", luck=t.luck_cost) if t.luck_cost else ""
        lines.append(render("rt_row", dl, tag=tag(row_mode(t)), roll=shown[t.roll_id], how=_both(f"rt_how_{t.how}"),
                            talent=part_name(t.talent_key, t.part), effect=effect, luck=luck))
    if getattr(roll, "replaces", None):
        lines.append(render("rt_replaces", lang, id=roll.related[roll.replaces]))
    if getattr(roll, "replaced_by", None):
        lines.append(render("rt_replaced_by", lang, id=roll.related[roll.replaced_by]))
    return "\n".join(lines) if lines else None


def check_talent_lines(rules: CampaignRules, target, lang: str, *, dice_on: bool = True,
                       capped_at: Optional[int] = None, failed: bool = False) -> List[str]:
    """``talent_check_lines`` for the rolling hero while the Pulp ruleset is in force for the roll."""
    inv = getattr(target, "investigator", None)
    if inv is None or rules.ruleset != PULP:
        return []
    return talent_check_lines(inv.talents, target.kind, target.key, lang, dice_on=dice_on, capped_at=capped_at,
                              failed=failed, alias=getattr(target, "alias", ""))
