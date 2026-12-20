"""Lane Po: the one comparison message of an opposed roll (cocbot/rolls/opposed.py)."""
from __future__ import annotations

from typing import Dict, Sequence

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
    if roll.luck_spent:                     # batch 15, lane L: a side's Luck, as /rolls shows it
        chosen += f" → {roll.effective:02d} 🍀{roll.luck_spent}"
    if not roll.bonus_penalty:
        return chosen
    shown = ", ".join(f"{c:02d}" for c in roll.dice.get("candidates") or ())
    return render("po_dice_bonus" if roll.bonus_penalty > 0 else "po_dice_penalty", lang, chosen=chosen,
                  n=abs(roll.bonus_penalty), all=shown)


def comparison(out: Opposed, names: Dict[int, str], lang: str, answer: Sequence[str] = (),
               after: Sequence[str] = ()) -> str:
    """Both sides (name, subject, value, dice, level) and the outcome. ``names``: display name by roll id. Fix run
    FX15W, W-4: ``answer``, the answering side's weapon lines (as its own post would show them), under the sides.
    Batch 16, lane T: ``after``, lines under the outcome (Insanely hard to hit's failed Dodge)."""
    return "\n".join([_comparison(out, names, lang, answer)] + list(after))


def _comparison(out: Opposed, names: Dict[int, str], lang: str, answer: Sequence[str] = ()) -> str:
    sides = (out.first, out.second)
    label = {r.id: who(r, names.get(r.id, "?"), lang) for r in sides}
    lines = [render("po_header", lang, a=out.first.id, b=out.second.id)]
    for r in sides:
        lines.append(render("po_side", lang, who=label[r.id], value=r.target,
                            subject=render("po_value", lang) if r.subject_kind == "numeric" else r.subject_label,
                            dice=_dice(r, lang), level=_level(out, r, lang), id=r.id))
    if answer:
        lines.append(render("fx15w_answer_weapon", lang, who=label[out.second.id]))
        lines.extend(answer)
    if out.combat is not None:                  # sweep C: an attack, judged by the book's tie rules
        lines.append(_attack_line(out, label, lang))
        if _escape_failed(out):                 # batch 16, C2-10 (Pulp Cthulhu pp. 63-64): it may have been an escape
            lines.append(render("b16c2_escape_failed", lang, who=label[out.first.id], attacker=label[out.second.id]))
        if out.assumed:                         # fx12b: who attacks, when the bot took it without being told
            attacker = out.first if out.attacker_id == out.first.id else out.second
            lines.append(render(f"fx12b_assumed_{out.assumed}", lang, attacker=label[attacker.id]))
        return "\n".join(lines)
    if out.winner is None:
        a, b = _level(out, out.first, lang), _level(out, out.second, lang)
        if a == b:
            lines.append(render("po_impasse", lang, level=a, value=out.first.target))
        else:                       # a fumble and a failure count alike: each named, "both" only when true
            lines.append(render("po_impasse_mixed", lang, level=a, other=b, value=out.first.target))
    else:
        loser = out.second if out.winner.id == out.first.id else out.first
        if out.by == "level":
            lines.append(render("po_win_level", lang, who=label[out.winner.id],
                                won=_level(out, out.winner, lang), lost=_level(out, loser, lang)))
        elif _level(out, out.winner, lang) != _level(out, loser, lang):
            lines.append(render("po_win_value_mixed", lang, who=label[out.winner.id],
                                wlevel=_level(out, out.winner, lang),
                                llevel=_level(out, loser, lang), won=out.winner.target,
                                lost=loser.target))
        else:
            lines.append(render("po_win_value", lang, who=label[out.winner.id],
                                level=_level(out, out.winner, lang), won=out.winner.target,
                                lost=loser.target))
    return "\n".join(lines)


def _escape_failed(out: Opposed) -> bool:
    """Batch 16, C2-10: an opposed roll started with Dodge and answered with a Fighting skill (not a Throw, not a typed
    value), the Fighting side winning: the Dodge may have been an attempt to get away (Pulp Cthulhu pp. 63-64, which
    the reference sends players to), which the bot cannot tell from an attack dodged late, so the post says both."""
    first, second = out.first, out.second
    if getattr(first.rules, "ruleset", None) != "pulp":     # fix run FX16 A, FA-7: standard 7e flees with no roll
        return False                                        # (Keeper Rulebook p. 108); only Pulp rolls it
    return (out.combat == "dodge" and out.by == "hit" and out.winner is not None and out.winner.id == second.id
            and first.subject_kind == "skill" and first.subject_key == "dodge"
            and second.subject_kind == "skill" and second.subject_key not in ("dodge", "throw"))


def _attack_line(out: Opposed, label: Dict[int, str], lang: str) -> str:
    """Sweep C: the outcome of an opposed attack (Keeper Rulebook p. 103)."""
    attacker = out.first if out.attacker_id == out.first.id else out.second
    defender = out.second if attacker is out.first else out.first
    kw = dict(attacker=label[attacker.id], defender=label[defender.id],
              alevel=_level(out, attacker, lang), dlevel=_level(out, defender, lang))
    if out.by == "ask":
        return render("sw_c_opp_ask", lang, **kw)
    if out.by == "firearm":         # fx12b: a firearm attack is not an opposed roll (Keeper Rulebook p. 113)
        line = render("fx12b_opp_firearm", lang, **kw)
        if defender.subject_kind == "skill" and defender.subject_key == "dodge":
            from cocbot.mechanics.checks import SuccessLevel
            ok = defender.effective_level not in (SuccessLevel.FAIL, SuccessLevel.FUMBLE)
            line += "\n" + render("fx12b_opp_cover_ok" if ok else "fx12b_opp_cover_fail", lang, **kw)
        return line
    if out.by == "no_hit":
        return render("sw_c_opp_no_hit", lang, **kw)
    tie = _same_rank(attacker, defender, out.jammed)
    if tie and out.winner is not None and out.by in ("hit", "dodged", "fought"):
        from cocbot.rolls.opposed import _lowered_to_01       # sweep D: Luck down to 01 broke the tie (P p. 62)
        if _lowered_to_01(out.winner):
            return render(f"sw_d_opp_tie_{out.by}", lang, luck=out.winner.luck_spent,
                          who=label[out.winner.id], **kw)
    if out.by == "hit":
        key = "sw_c_opp_hit_dodge" if out.combat == "dodge" else (
            "sw_c_opp_hit_fight_tie" if tie else "sw_c_opp_hit_fight")
        return render(key, lang, **kw)
    if out.by == "dodged":
        return render("sw_c_opp_dodged_tie" if tie else "sw_c_opp_dodged", lang, **kw)
    return render("sw_c_opp_fought", lang, **kw)


def _same_rank(a: Roll, b: Roll, jammed=()) -> bool:
    from cocbot.rolls.opposed import rank
    return rank(a, jammed) == rank(b, jammed)


def _level(out: Opposed, roll: Roll, lang: str) -> str:
    """A side's level as named in the comparison; fix run FX16 A, FA-1: a malfunction named as one, as /rolls names it."""
    if roll.id in out.jammed:
        return render("fx12b_rolls_malfunction", lang, level=level_name(roll.effective_level, lang))
    return level_name(roll.effective_level, lang)


__all__ = ["comparison", "who"]
