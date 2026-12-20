"""Lane Rs3: the public post of a Sanity roll's loss (cocbot.campaigns.sanity_loss) and its edit after a reduction.

The dice (or the fumble's maximum, or the number typed), the loss, SAN old → new in /adjust's words, the reminder at
a loss of 5 or more (Keeper Rulebook pp. 155-156) decided on the Sanity finally lost, and on a failed roll the
reminder that the Keeper picks an involuntary action (p. 154).
"""
from __future__ import annotations

import re
from typing import List, Optional

from cocbot.campaigns.sanity_loss import SanityLoss
from cocbot.i18n import render
from cocbot.ui.keeper_text import resource_name
from cocbot.ui.quick_adjust_text import SANITY_REMINDER_LOSS


def _dice_line(rec: SanityLoss, lang: str) -> str:
    if rec.uncut is not None:                           # lane IN: the dice as rolled, before the creature's cap
        from dataclasses import replace
        rec = replace(rec, loss=rec.uncut)
    if getattr(rec, "halved_from", None) is not None:   # batch 16 N-4: as rolled, before Mythos Hardened halved it
        from dataclasses import replace
        rec = replace(rec, loss=rec.halved_from)
    if rec.dice:
        shown = " + ".join(str(d) for d in rec.dice)
        mod = re.search(r"([+-])(\d+)$", rec.side)          # the side's modifier (2D6-2), shown as typed
        if mod:
            shown += f" {mod.group(1)} {mod.group(2)}"
        return render("rs3_rolled", lang, side=rec.side, dice=shown, loss=rec.loss)
    if rec.fumble and "D" in rec.side:
        return render("rs3_fumble_max", lang, side=rec.side, loss=rec.loss)
    return render("rs3_fixed", lang, loss=rec.loss)


def _lines(rec: SanityLoss, lang: str, reduced=None, insanity_line: bool = True) -> List[str]:
    result = "fumble" if rec.fumble else "failure" if rec.failed else "success"
    lines = [render("rs3_head", lang, name=rec.investigator_name, campaign=rec.campaign_name, roll=rec.roll_id,
                    result=render(f"rs3_result_{result}", lang)),
             _dice_line(rec, lang)]
    if getattr(rec, "halved_from", None) is not None:   # batch 16 N-4 (Keeper Rulebook p. 169)
        half = rec.uncut if rec.uncut is not None else rec.loss
        lines.append(render("b16n_hardened_halved", lang, name=rec.investigator_name, rolled=rec.halved_from, loss=half))
    if rec.creature is not None:                        # lane IN: getting used to a horror (Keeper Rulebook p. 169)
        kept = rec.lost                                 # after a reduction with Luck, what is left of it
        if reduced is not None and getattr(reduced, "sanity_loss_after", None) is not None:
            kept = min(rec.lost, int(reduced.sanity_loss_after))
        params = dict(name=rec.investigator_name, creature=rec.creature, had=rec.had, cap=rec.cap, uncut=rec.uncut,
                      loss=rec.loss, now=(rec.had or 0) + kept)
        code = ("in_over" if rec.loss == 0 and (rec.had or 0) > (rec.cap or 0) else     # B10 fix, T5: not "15 of 8"
                "in_used" if rec.loss == 0 and (rec.uncut or 0) > 0 else
                "in_cut" if rec.uncut is not None and rec.uncut > rec.loss else "in_under")
        lines.append(render(code, lang, **params))
    old, new, lost = rec.old, rec.new, rec.lost       # this roll's loss; after a reduction, what is left of it
    if reduced is not None:
        lines.append(render("rs3_reduced", lang, name=rec.investigator_name, cost=reduced.luck_cost,
                            before=reduced.luck_before, after=reduced.luck_after, loss=rec.loss,
                            final=reduced.sanity_loss_after))
        if reduced.san_before is not None and reduced.san_after is not None:
            # SAN as it is now: the give-back from the Sanity the reduction found (later changes included)
            old, new = int(reduced.san_before), int(reduced.san_after)
        if reduced.sanity_loss_after is not None:       # what is left of the loss, as the day's total counts it
            lost = min(rec.lost, int(reduced.sanity_loss_after))
    if rec.loss == 0:
        lines.append(render("rs3_nothing", lang))
    else:
        line = render("qa_line", lang, field=resource_name("san", lang), old=old, new=new, max=rec.maximum,
                      diff=f"{new - old:+d}")
        if new == 0:
            line += render("kp_reaches_zero", lang)
        lines.append(f"• {line}")
    if lost >= SANITY_REMINDER_LOSS and insanity_line:     # lane S2: False when the post carries Roll INT
        lines.append(render("qa_san_insanity", lang, loss=lost))
    if getattr(rec, "hardened_set", False):             # batch 16 N-4: said once, on the loss that set it
        code = "b16n_hardened_set"
        if reduced is not None:
            code = "fx18r_mark_removed" if rec.hardened_withdrawn else "fx18r_mark_stays"
        lines.append(render(code, lang, name=rec.investigator_name))
    return lines


def loss_text(rec: SanityLoss, lang: str, reduced: Optional[object] = None, insanity_line: bool = True) -> str:
    """reduced: the PulpActionResult of the player's reduction with Luck, once made."""
    if lang == "both":
        en = "\n".join(_lines(rec, "en", reduced, insanity_line))
        zh = "\n".join(_lines(rec, "zh", reduced, insanity_line))
        return en if en == zh else f"{en}\n{zh}"
    return "\n".join(_lines(rec, lang, reduced, insanity_line))


__all__ = ["loss_text"]
