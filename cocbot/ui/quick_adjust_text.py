"""Lane Rs1: what `/adjust` and `/keeper adjust` post (cocbot.campaigns.quick_adjust).

One line per change (old → new of the maximum, the signed difference, where a relative change stopped, the panel's
"reaches 0" mark), the hit's outcome for an HP loss in a Pulp campaign in `/pulp wound`'s words, a reminder on a Sanity loss of
5 or more (docs/PULP.md, Keeper Rulebook p. 155), and the reason.
"""
from __future__ import annotations

from typing import List

from cocbot.campaigns.quick_adjust import QuickChange, QuickResult
from cocbot.i18n import render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import resource_name

SANITY_REMINDER_LOSS = 5        # docs/PULP.md: one loss of 5 or more calls for an INT roll (Keeper Rulebook p. 155)


def wound(c: QuickChange, ruleset: str):
    """The outcome of a relative HP loss (cocbot.pulp.rules.wound_outcome on the HP before and the loss asked for) when
    the campaign plays Pulp: the test /pulp wound makes for a participant (its hero's rules are the campaign's), so the
    two never disagree about the same investigator in the same campaign, whatever the investigator's own ruleset. None
    for a set value, a gain, another field, a standard 7e campaign, or a maximum below 1 (/pulp wound refuses it)."""
    if c.field != "hp" or ruleset != PULP or c.asked is None or c.asked >= 0 or c.maximum < 1:
        return None
    return R.wound_outcome(c.maximum, c.old, -c.asked)


def sanity_loss(c: QuickChange) -> int:
    """The Sanity actually lost by a relative change when it is 5 or more, else 0 (no reminder)."""
    if c.field != "san" or c.asked is None:
        return 0
    loss = c.old - c.new
    return loss if loss >= SANITY_REMINDER_LOSS else 0


def change_line(c: QuickChange, lang: str) -> str:
    diff = f"{c.applied:+d}"
    line = render("qa_line", lang, field=resource_name(c.field, lang), old=c.old, new=c.new, max=c.maximum, diff=diff)
    if c.stopped:
        line += render("qa_stopped", lang, asked=f"{c.asked:+d}", limit=c.new)
    if c.new == 0:
        line += render("kp_reaches_zero", lang)
    return f"• {line}"


def result_text(res: QuickResult, lang: str) -> str:
    inv = res.investigator
    lines: List[str] = [render("qa_head", lang, name=inv.name, campaign=res.campaign.name)]
    lines += [change_line(c, lang) for c in res.changes]
    for c in res.changes:
        w = wound(c, res.ruleset)
        if w is not None:
            lines.append(render(f"pp_wound_{w.outcome}", lang, max=w.max_hp))
        loss = sanity_loss(c)
        if loss:
            lines.append(render("qa_san_insanity", lang, loss=loss))
    if res.reason:
        lines.append(f"_{res.reason}_")
    return "\n".join(lines)


__all__ = ["result_text", "change_line", "sanity_loss", "wound"]
