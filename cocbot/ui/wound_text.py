"""Wound and healing results, including changes to campaign marks."""
from __future__ import annotations

from typing import Optional, Sequence

from engine.text.i18n import render
from cocbot.pulp import rules as R
from cocbot.pulp.condition_text import change_lines
from cocbot.pulp.states import dying_removed
from cocbot.ui.talent_text import keeper_applies, moment_lines, tag


def state_lines(changes, lang: str, stabilised: bool = False) -> str:
    """The lines for the states a change set or removed ("" when none), led by a newline. ``stabilised``:
    healing that ended Dying says the hero is stabilised."""
    if not changes:
        return ""
    lines = change_lines(changes, lang)
    if stabilised:
        lines += [render("s1_stabilised", lang, name=c.name) for c in dying_removed(changes)]
        # (pp. 66-67): back from the edge of death, a Sanity roll (0/1) follows
        lines += [render("sw_w_saved_san_typed", lang, name=c.name) for c in dying_removed(changes)
                  if not getattr(c, "std", False)]
    return "".join("\n" + line for line in lines)


# --- wounds (2.16) and healing (2.15) ----------------------------------------------------------------

def wound_line_code(w) -> str:
    """The line naming a hit's outcome; a small hit on a hero already at 0 is not called "not dying" (the hero may be
    Dying or Dead already)."""
    if w.outcome == "unconscious" and getattr(w, "hp_before", None) == 0:
        return "s1_wound_zero_small"
    return f"pp_wound_{w.outcome}"


def wound_text(name: str, w, campaign_name: Optional[str], lang: str, talents: Sequence[str] = (),
               applied: bool = False, judged: bool = False, already_dead: bool = False) -> str:
    """The full arithmetic for a preview, a personal wound or a cost."""
    from cocbot.ui.quick_adjust_text import format_hit
    hit = format_hit(lang, name=name, wound=w, already_dead=already_dead)
    lines = [hit.outcome]
    if w.outcome != "hurt":
        lines.append(render("pp_wound_rule", lang))
    lines.append(render("pp_wound_note_applied" if applied else "s1_wound_note_zero" if judged else "pp_wound_note_lookup",
                        lang))
    if not applied:
        lines.insert(0, hit.change)
    if w.outcome == "dead" and campaign_name is None:   # in a campaign the Dead mark's lines say it
        lines.append(render("sw_w_blaze", lang))
    return "\n".join(lines + moment_lines(talents, "wound", lang, keeper_applies(context=campaign_name)))


def heal_text(res, lang: str) -> str:
    """A healing result (``PulpService.heal``): the dice or the day's amount, the arithmetic up to the
    maximum, and that it was saved (in a campaign too) or changed nothing. Numbers from the result only."""
    name, amount, hp, hp_max, new_hp = res.investigator_name, res.heal_amount, res.hp_before, res.hp_max, res.hp_after
    if res.heal_kind == "natural":
        base = amount - (1 if res.medicine_success else 0)
        parts = render("pp_heal_med", lang) if res.medicine_success else ""
        lines = [render("pp_heal_natural", lang, name=name, base=base, parts=parts, amount=amount)]
        if res.quick_healer:            # the automatic part on its own tagged line
            lines.append(render("pp_heal_quick", lang, tag=tag("auto"), per_day=base, normal=R.NATURAL_PER_DAY))
        if getattr(res, "talents_suspended", False):    # Quick Healer held, not counted (Amnesia)
            lines.append(render("am_heal_quick_off", lang, name=name))
    else:
        how = (render("pp_heal_dice", lang, die=res.dice[0], amount=amount) if res.dice
               else render("pp_heal_extreme", lang, amount=amount))
        lines = [render(f"pp_heal_{res.heal_kind}", lang, name=name, how=how)]
    if hp + amount > hp_max:
        lines.append(render("con1d_healing_limit", lang, amount=amount, max=hp_max))
    if not res.heal:
        lines.append(render("pp_heal_at_max", lang))
    else:
        lines.append(render("pp_heal_applied_campaign" if res.campaign_id is not None else "pp_heal_applied", lang))
    return "\n".join(lines) + state_lines(getattr(res, "states", ()), lang, stabilised=True)
