"""Lane Po: the one comparison message of an opposed roll (cocbot/rolls/opposed.py)."""
from __future__ import annotations

from typing import Dict

from cocbot.i18n import render
from cocbot.rolls.opposed import Opposed
from cocbot.rolls.service import Roll
from cocbot.ui.roll_text import level_name


def who(roll: Roll, display_name: str, lang: str) -> str:
    """"Ada · alice" for an investigator; "alice (non-player character)" for a typed value."""
    if roll.investigator_name:
        return f"{roll.investigator_name} · {display_name}"
    return render("po_npc", lang, name=display_name)


def _dice(roll: Roll, lang: str) -> str:
    chosen = f"{roll.natural:02d}"
    if not roll.bonus_penalty:
        return chosen
    shown = ", ".join(f"{c:02d}" for c in roll.dice.get("candidates") or ())
    return render("po_dice_bonus" if roll.bonus_penalty > 0 else "po_dice_penalty", lang, chosen=chosen,
                  n=abs(roll.bonus_penalty), all=shown)


def comparison(out: Opposed, names: Dict[int, str], lang: str) -> str:
    """Both sides (name, subject, value, dice, level) and the outcome. ``names``: display name by roll id."""
    sides = (out.first, out.second)
    label = {r.id: who(r, names.get(r.id, "?"), lang) for r in sides}
    lines = [render("po_header", lang, a=out.first.id, b=out.second.id)]
    for r in sides:
        lines.append(render("po_side", lang, who=label[r.id], value=r.target,
                            subject=render("po_value", lang) if r.subject_kind == "numeric" else r.subject_label,
                            dice=_dice(r, lang), level=level_name(r.effective_level, lang), id=r.id))
    if out.winner is None:
        lines.append(render("po_impasse", lang, level=level_name(out.first.effective_level, lang),
                            value=out.first.target))
    else:
        loser = out.second if out.winner.id == out.first.id else out.first
        if out.by == "level":
            lines.append(render("po_win_level", lang, who=label[out.winner.id],
                                won=level_name(out.winner.effective_level, lang),
                                lost=level_name(loser.effective_level, lang)))
        else:
            lines.append(render("po_win_value", lang, who=label[out.winner.id],
                                level=level_name(out.winner.effective_level, lang), won=out.winner.target,
                                lost=loser.target))
    return "\n".join(lines)


__all__ = ["comparison", "who"]
