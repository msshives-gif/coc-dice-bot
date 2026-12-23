"""Format a Sanity loss, changes after a reduction or revert, and the result of a Mythos ruling."""
from __future__ import annotations

from typing import List, Optional

from cocbot.campaigns import sanity_day as SD
from cocbot.campaigns.sanity_mythos import MythosResult
from cocbot.campaigns.sanity_revert import Settled
from engine.text.i18n import Msg, render
from cocbot.pulp.condition_text import condition_name, condition_text
from cocbot.rulesets import PULP
from engine.table.console_text import mention


def _name(ins: SD.Insanity, lang: str):
    """An insanity's condition named by its key in the reader's language (each language its own, in both)."""
    return condition_name(None, ins.key, ins.label, lang)


def _int_prompt(news, lang):
    insane = news.insanity(SD.INDEFINITE) or news.insanity(SD.PERMANENT)
    if news.int_typed:
        code = "cs_s_int_line_insane" if insane else "s2_int_line"
    else:
        code = "fx16l_int_line_insane" if insane else "fx16l_int_line"
    return render(code, lang, loss=news.loss, name=news.name)


def _fallback(news, lang):
    return render("tr2_int_typed" if news.int_typed else "tr2_int_manual", lang, name=news.name)


def news_lines(news: SD.News, lang: str, button: bool,
               bouts: Optional[bool] = None, earlier: bool = False, part_of_bout: bool = False) -> List[str]:
    """The lines a loss's post carries. button: the post carries Roll INT. earlier: the loss was of an earlier
    game day, so no insanity is announced for it (withdrawn_lines says what stands). part_of_bout: the loss
    is part of a bout just rolled (Insane recall's point, Pulp Cthulhu p. 77), so it brings no other bout."""
    st = news.state
    pre = "fx3_" if earlier else ""             # an earlier day's loss is "that day", not "today"
    lines = [render(pre + "s2_day_line", lang, day=st.day, lost=st.lost, at=st.threshold, start=st.start_san)
             if st.threshold is not None else render(pre + "s2_day_line_none", lang, day=st.day, lost=st.lost)]
    if news.int_roll:
        if news.int_rolled:
            if news.restored:
                lines.append(render("fx18q_restored", lang, loss=news.loss, label=_name(news.restored, lang)))
            else:
                lines.append(render("s2_int_line_done", lang, loss=news.loss))
        elif news.san <= 0:                     # at Sanity 0 no INT roll is offered
            lines.append(render("cs_s_int_at_zero", lang, loss=news.loss, name=news.name))
        elif button:                            # beside an insanity, a failure avoids only this
            lines.insert(0, _int_prompt(news, lang))
        else:
            lines.append(render("qa_san_insanity", lang, loss=news.loss))
    if earlier:
        return lines
    ind = news.insanity(SD.INDEFINITE)
    if ind is not None and ind.held:
        lines.append(render("s2_indefinite_held", lang, name=news.name, lost=st.lost, start=st.start_san,
                            at=st.threshold, label=_name(ind, lang)))
    elif ind is not None:
        lines.append(render("s2_indefinite", lang, name=news.name, lost=st.lost, start=st.start_san, at=st.threshold,
                            label=_name(ind, lang)))
    perm = news.insanity(SD.PERMANENT)
    if perm is not None:
        lines.append(render("s2_permanent", lang, name=news.name, label=_name(perm, lang)))
        if news.ruleset == PULP:
            lines.append(render("fx18z_blaze", lang))
    if part_of_bout:
        if news.loss > 0 and (news.again is not None or onset_event(news) is not None):
            lines.append(render("fx13s_recall_no_bout", lang, name=news.name))
    elif news.again is not None and news.loss > 0:      # already insane, another bout (pp. 156-158)
        held = condition_name(None, news.again[0], news.again[1], lang)
        lines.append(render("in_again", lang, name=news.name, label=held))
        here = news.again_first if bouts is None else bouts        # bouts: the post carries the buttons
        if news.ruleset == PULP:
            lines.append(render("in_again_buttons" if here else "in_again_offered", lang))
        else:                                       # a standard 7e campaign rolls the 7e tables
            lines.append(render("sw_s_bout_buttons_7e" if here else "sw_s_bout_offered_7e", lang))
    elif news.bout_rolled:
        lines.append(render("fx13s_bout_rolled_line", lang, name=news.name))
    elif news.restored:
        lines.append(render("s2_bout_offer" if news.ruleset == PULP else "sw_s_bout_offer_7e", lang))
    elif onset_event(news) is not None:             # becoming indefinitely insane begins with a bout
        here = True if bouts is None else bouts
        lines.append(render(("s2_bout_offer" if news.ruleset == PULP else "sw_s_bout_offer_7e") if here else
                            ("in_again_offered" if news.ruleset == PULP else "sw_s_bout_offered_7e"), lang))
    if news.new_insanity or news.restored:
        lines.append(render("s2_mythos_offer", lang))
    if button and news.int_roll and not news.int_rolled and news.san > 0:
        lines.append(_fallback(news, lang))
    return lines


def onset_event(news: SD.News) -> Optional[int]:
    """The indefinite insanity this loss set (not one held already): its event, for its bout; None."""
    ind = news.insanity(SD.INDEFINITE)
    return ind.event_id if ind is not None and not ind.held and news.loss > 0 else None


def withdrawn_lines(settled: Optional[Settled], lang: str) -> List[str]:
    """What a revert or a reduction did to the bot's insanities (sanity_revert.settle_in_tx): each one withdrawn and why,
    the Mythos gain made for it (given back, or left to the Keeper), an insanity a revert set, and one line for those
    the hero still holds."""
    if settled is None:
        return []
    st, name = settled.state, settled.name
    out: List[str] = []
    for w in settled.withdrawn:
        why = (Msg("s2_why_reverted") if w.key == SD.TEMPORARY else
               Msg("s2_why_under", lost=st.lost, at=st.threshold) if w.key == SD.INDEFINITE and
               st.threshold is not None else
               Msg("s2_why_no_day") if w.key == SD.INDEFINITE else Msg("s2_why_above_zero"))
        out.append(render("s2_withdrawn", lang, name=w.name, label=condition_name(None, w.key, w.label, lang), why=why))
        if w.mythos is not None:
            cm_old, cm_new, max_old, max_new = w.mythos
            out.append(render("s2_mythos_back", lang, name=w.name, old=cm_old, new=cm_new, max_old=max_old,
                              max_new=max_new))
            if w.hardened_withdrawn:
                out.append(render("fx17c_hardened_back", lang, name=w.name))
        elif w.mythos_by_hand is not None:
            out.append(render("s2_mythos_by_hand", lang, name=w.name, then=w.mythos_by_hand[0],
                              now=w.mythos_by_hand[1]))
    for ins in settled.set_now:
        if ins.key == SD.INDEFINITE:
            out.append(render("s2_indefinite", lang, name=name, lost=st.lost, start=st.start_san, at=st.threshold,
                              label=_name(ins, lang)))
        elif ins.key == SD.PERMANENT:
            out.append(render("s2_permanent", lang, name=name, label=_name(ins, lang)))
            if settled.pulp:
                out.append(render("fx18z_blaze", lang))
    if settled.held:
        def items(c: str) -> str:
            return ", ".join(render("s2_still_item", c, label=condition_text(None, h.key, h.label, c), day=h.day)
                             for h in settled.held)
        labels = {c: items(c) for c in ("en", "zh")} if lang == "both" else items(lang)
        if st.threshold is not None:
            out.append(render("s2_still_held", lang, name=name, day=st.day, lost=st.lost, at=st.threshold,
                              labels=labels))
        else:
            out.append(render("s2_still_held_none", lang, name=name, day=st.day, lost=st.lost, labels=labels))
    if settled.earlier is not None:                 # an earlier day's marks are the Keeper's
        # The same game day: the change was before the hero's latest return, which started the day's count again.
        # A reduction, or its give-back reverted, is made after the return: the line dates the original loss.
        stem = "sanity_loss_before_return" if getattr(settled, "of_loss", False) else "sanity_revert_before_return"
        codes = ((stem + "_zero", stem, stem + "_none")
                 if settled.earlier == st.day else ("fx2_earlier_day_zero", "fx_y_earlier_day", "fx_y_earlier_day_none"))
        code = codes[0] if getattr(settled, "san_zero", False) else codes[1] if settled.held else codes[2]
        out.append(render(code, lang, then=settled.earlier, day=st.day, name=name))
    return out


def mythos_text(res: MythosResult, keeper_id: object, lang: str) -> str:
    text = render("s2_mythos_post", lang, keeper=mention(keeper_id), name=res.name, old=res.cm_old, new=res.cm_new,
                  gain=res.gain, why={c: render("s2_mythos_why_first" if res.first else "s2_mythos_why_later", c)
                                      for c in ("en", "zh")},
                  max_old=res.max_old, max_new=res.max_new)
    if getattr(res, "permanent", False):                  # the lowered maximum brought Sanity to 0
        text += "\n" + render("s2_permanent", lang, name=res.name,
                              label={c: render("s2_cond_permanent", c) for c in ("en", "zh")})
        if res.pulp:
            text += "\n" + render("fx18z_blaze", lang)
        text += "\n" + render("fx3_mythos_way", lang)      # the way out is by hand
    return text
