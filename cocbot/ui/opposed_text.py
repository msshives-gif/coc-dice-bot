"""The one comparison message of an opposed roll (cocbot/rolls/opposed.py)."""
from __future__ import annotations

from typing import Dict, Sequence

from cocbot.rolls.outcome import outcome
from cocbot.i18n import render
from cocbot.rolls.opposed import Opposed
from cocbot.rolls.service import Roll
from cocbot.ui.roll_text import actor_name, dodge_lines, level_name


def who(roll: Roll, display_name: str, lang: str) -> str:
    """Name the investigator and any distinct player, or the NPC for a typed value."""
    if roll.investigator_name:
        return actor_name(roll, display_name)
    return render("po_npc", lang)


def _dice(roll: Roll, lang: str) -> str:
    chosen = f"{roll.natural:02d}"
    if roll.luck_spent:                     # a side's Luck, as /rolls shows it
        chosen += f" → {roll.effective:02d} 🍀{roll.luck_spent}"
    if not roll.bonus_penalty:
        return chosen
    shown = ", ".join(f"{c:02d}" for c in roll.dice.get("candidates") or ())
    return render("po_dice_bonus" if roll.bonus_penalty > 0 else "po_dice_penalty", lang, chosen=chosen,
                  n=abs(roll.bonus_penalty), all=shown)


def comparison(out: Opposed, names: Dict[int, str], lang: str, answer: Sequence[str] = (),
               after: Sequence[str] = ()) -> str:
    """Both sides (name, subject, value, dice, level) and the outcome. ``names``: display name by roll id.
    ``answer``, the answering side's weapon lines (as its own post would show them), under the sides.
    ``after``, lines under the outcome (Insanely hard to hit's failed Dodge)."""
    return "\n".join([_comparison(out, names, lang, answer)] + list(after))


def _comparison(out: Opposed, names: Dict[int, str], lang: str, answer: Sequence[str] = ()) -> str:
    sides = (out.first, out.second)
    label = {r.id: who(r, names.get(r.id, "?"), lang) for r in sides}
    lines = [render("po_header", lang, a=out.first.id, b=out.second.id)]
    for r in sides:
        lines.append(render("po_side", lang, who=label[r.id], value=r.target,
                            subject=render("po_value", lang) if r.subject_kind == "numeric" else r.subject_label,
                            dice=_dice(r, lang), level=_level(r, lang), id=r.id))
        if r.dice.get("capped"):
            lines.append(render("fx18w_cap", lang))
        typed = r.subject_kind == "numeric" and out.combat == "dodge" and out.attacker_id != r.id
        lines.extend(dodge_lines(r, lang, typed_dodge=typed))
    if answer:
        lines.append(render("fx15w_answer_weapon", lang, who=label[out.second.id]))
        lines.extend(answer)
    if out.by == "waiting":
        lines.append(render("fx17b2_dodge_wait", lang))
        return "\n".join(lines)
    if out.combat is not None:                  # an attack, judged by the book's tie rules
        lines.insert(0, _attack_line(out, label, lang))
        if out.possible_escape:
            lines.append(render("b16c2_escape_failed", lang, who=label[out.first.id], attacker=label[out.second.id]))
        if out.assumed:                         # who attacks, when the bot took it without being told
            attacker = out.first if out.attacker_id == out.first.id else out.second
            lines.insert(1, render(f"fx12b_assumed_{out.assumed}", lang, attacker=label[attacker.id],
                                   judge=render("tr1_keeper" if out.first.campaign_id else "tr1_rollers", lang)))
        return "\n".join(lines)
    if out.winner is None:
        a, b = _level(out.first, lang), _level(out.second, lang)
        if a == b:
            lines.append(render("po_impasse", lang, level=a, value=out.first.target))
        else:                       # a fumble and a failure count alike: each named, "both" only when true
            lines.append(render("po_impasse_mixed", lang, level=a, other=b, value=out.first.target))
    else:
        loser = out.second if out.winner.id == out.first.id else out.first
        if out.by == "level":
            lines.append(render("po_win_level", lang, who=label[out.winner.id],
                                won=_level(out.winner, lang), lost=_level(loser, lang)))
        elif _level(out.winner, lang) != _level(loser, lang):
            lines.append(render("po_win_value_mixed", lang, who=label[out.winner.id],
                                wlevel=_level(out.winner, lang),
                                llevel=_level(loser, lang), won=out.winner.target,
                                lost=loser.target))
        else:
            lines.append(render("po_win_value", lang, who=label[out.winner.id],
                                level=_level(out.winner, lang), won=out.winner.target,
                                lost=loser.target))
    return "\n".join(lines)


def _attack_line(out: Opposed, label: Dict[int, str], lang: str) -> str:
    """The outcome of an opposed attack (Keeper Rulebook p. 103)."""
    attacker = out.first if out.attacker_id == out.first.id else out.second
    defender = out.second if attacker is out.first else out.first
    kw = dict(attacker=label[attacker.id], defender=label[defender.id],
              alevel=_level(attacker, lang), dlevel=_level(defender, lang))
    if out.by == "ask":
        return render("sw_c_opp_ask", lang, judge=render("tr1_keeper" if out.first.campaign_id else "tr1_rollers", lang),
                      **kw)
    if out.by == "firearm":         # a firearm attack is not an opposed roll (Keeper Rulebook p. 113)
        line = render("fx12b_opp_firearm", lang, **kw)
        if defender.subject_kind == "skill" and defender.subject_key == "dodge":
            ok = outcome(defender).passed
            line += "\n" + render("fx12b_opp_cover_ok" if ok else "fx12b_opp_cover_fail", lang, **kw)
        return line
    if out.by == "no_hit":
        return render("sw_c_opp_no_hit", lang, **kw)
    tie = _same_rank(attacker, defender)
    if tie and out.winner is not None and out.by in ("hit", "dodged", "fought"):
        if outcome(out.winner).lowered_to_one:
            return render(f"sw_d_opp_tie_{out.by}", lang, luck=out.winner.luck_spent,
                          who=label[out.winner.id], **kw)
    if out.by == "hit":
        key = "sw_c_opp_hit_dodge" if out.combat == "dodge" else (
            "sw_c_opp_hit_fight_tie" if tie else "sw_c_opp_hit_fight")
        return render(key, lang, **kw)
    if out.by == "dodged":
        return render("sw_c_opp_dodged_tie" if tie else "sw_c_opp_dodged", lang, **kw)
    return render("sw_c_opp_fought", lang, **kw)


def _same_rank(a: Roll, b: Roll) -> bool:
    from cocbot.rolls.opposed import rank
    return rank(a) == rank(b)


def _level(roll: Roll, lang: str) -> str:
    """A side's level as named in the comparison, including any malfunction."""
    result = outcome(roll)
    if result.waiting:
        return render("fx17b2_pending", lang)
    if result.malfunction:
        return render("fx12b_rolls_malfunction", lang, level=level_name(result.rolled, lang))
    return level_name(result.level, lang)


__all__ = ["comparison", "who"]
