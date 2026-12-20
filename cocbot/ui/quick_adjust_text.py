"""Lane Rs1: what `/adjust` and `/keeper adjust` post (cocbot.campaigns.quick_adjust).

One line per change (old → new of the maximum, the signed difference, where a relative change stopped, the panel's
"reaches 0" mark; a change fully stopped at a bound says so), the hit's outcome for an HP loss in a Pulp campaign in
`/pulp wound`'s words, a reminder on a Sanity loss of 5 or more (docs/PULP.md, Keeper Rulebook p. 155), and the
reason. Lane Un-c: a loss typed as a new total gets the same follow-up lines as a relative one; in bilingual mode the
whole text is built once per language.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

from cocbot.campaigns.quick_adjust import QuickChange, QuickResult
from cocbot.i18n import render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import resource_name

SANITY_REMINDER_LOSS = 5        # docs/PULP.md: one loss of 5 or more calls for an INT roll (Keeper Rulebook p. 155)

_MARKDOWN = re.compile(r"([\\*_~`|])")


def escape_markdown(text: str) -> str:
    """lane Un-c: a typed reason shown as it was typed (Discord markdown characters escaped)."""
    return _MARKDOWN.sub(r"\\\1", text)


def wound(c: QuickChange, ruleset: str):
    """The outcome of an HP loss (cocbot.pulp.rules.wound_outcome on the HP before and the loss: the amount asked for
    a relative change, old minus new for a typed total) when the campaign plays Pulp: the test /pulp wound makes for a
    participant (its hero's rules are the campaign's), so the two never disagree about the same investigator in the
    same campaign. None for a gain, a change that applied nothing, another field, a standard 7e campaign, or a maximum
    below 1 (/pulp wound refuses it)."""
    if c.field != "hp" or ruleset != PULP or c.loss <= 0 or c.maximum < 1:
        return None
    if not c.applied and c.old != 0:            # stopped at the maximum: no hit
        return None
    return R.wound_outcome(c.maximum, c.old, c.loss)         # a hit on a hero at 0 too: it is judged


def sanity_loss(c: QuickChange) -> int:
    """The Sanity actually lost by one change when it is 5 or more, else 0 (no reminder)."""
    if c.field != "san":
        return 0
    loss = c.old - c.new
    return loss if loss >= SANITY_REMINDER_LOSS else 0


def change_line(c: QuickChange, lang: str) -> str:
    if not c.applied:                       # fully stopped at a bound: listed, nothing changed
        code = "un_at_zero" if c.new == 0 else "un_at_max"
        return "• " + render(code, lang, field=resource_name(c.field, lang), value=c.new, max=c.maximum,
                             asked=f"{c.asked:+d}")
    diff = f"{c.applied:+d}"
    line = render("qa_line", lang, field=resource_name(c.field, lang), old=c.old, new=c.new, max=c.maximum, diff=diff)
    if c.stopped:
        line += render("qa_stopped", lang, asked=f"{c.asked:+d}", limit=c.new)
    if c.new == 0:
        line += render("kp_reaches_zero", lang)
    return f"• {line}"


@dataclass(frozen=True)
class HitText:
    change: str
    outcome: str
    armour: str


def format_hit(lang, *, change=None, wound=None, final=(), marks=(), source="typed",
               name=None, conn=None, iid=None, armour=None, own=None, already_dead=False):
    """Shared hit lines. Personal previews and psychic costs use the full arithmetic.
    In a group only show instructions the final marks still permit."""
    from cocbot.campaigns.hits import SOURCES
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO
    from cocbot.ui.pulp_text import wound_line_code
    policy = SOURCES[source]
    line = change_line(change, lang) if change else ""
    result = ""
    if wound:
        w = wound
        if change is None:
            line = render("pp_wound_head", lang, name=name, hp=w.hp_before, max=w.max_hp,
                          damage=w.damage, after=w.hp_after)
        fallen = {DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO}.intersection(final)
        if already_dead or (DEAD in final and w.outcome != "dead"):
            if already_dead or (w.hp_before == 0 and not marks):
                result = render("fx18f3_dead", lang)
        elif not ((w.outcome in ("con_roll", "hurt") and fallen) or (w.outcome == "unconscious" and DYING in final)):
            result = render(wound_line_code(w), lang, max=w.max_hp)
    notes = []
    if policy.armour == "note" and conn is not None and iid is not None:
        from cocbot.characters.sheet_rest import load
        worn = load(conn, iid).armour
        if worn:
            notes.append(render("cb_armour_note", lang, name=name, armour=worn))
    elif policy.armour == "subtract":
        if armour is not None:
            notes.append(render("cb_applied_typed", lang, armour=armour))
        if own:
            notes.append(render("cb_applied_own", lang, name=name, armour=own))
    return HitText(line, result, "\n".join(notes))


def armour_note(conn, investigator_id, name, lang, source="typed"):
    return format_hit(lang, conn=conn, iid=investigator_id, name=name, source=source).armour or None


def _lines(res: QuickResult, lang: str, insanity_line: bool = True, final=None) -> List[str]:
    inv = res.investigator
    if final is None:
        latest = {s.key: s for s in res.states}
        final = {s.key for s in latest.values() if s.added or s.kept}
    lines: List[str] = []
    extra = []
    prior = getattr(res, "prior_hp", None)
    for c in res.changes:
        if c.refused_dead:
            lines.append(render("fxca_dead_hit", lang, n=c.loss))
            continue
        owner = prior if prior and any(c is first for first in prior.changes) else res
        receipt = getattr(owner, "receipt", None)
        if c.field == "hp":
            hit = format_hit(lang, change=c, wound=receipt.wound if receipt else wound(c, res.ruleset),
                             final=final, marks=res.states, source=receipt.source if receipt else "typed")
            if not c.applied:
                lines.append(hit.change)
            if hit.outcome:
                extra.append(hit.outcome)
        elif not c.applied:
            lines.append(change_line(c, lang))
        if c.field == "mp" and c.applied > 0 and c.new > c.maximum:     # batch 16 N-2 (Keeper Rulebook p. 176)
            extra.append(render("b16n_mp_above", lang, new=c.new, max=c.maximum))
        loss = sanity_loss(c)
        if loss and insanity_line:          # lane S2: False when the post carries Roll INT (sanity_day_views)
            extra.append(render("qa_san_insanity", lang, loss=loss))
    lines.extend(extra)
    if getattr(res, "halved", None):            # fix FX16N, N-2: a loss the bot rolled, halved (Keeper Rulebook p. 169)
        lines.append(render("b16n_hardened_halved", lang, name=inv.name, rolled=res.halved[0], loss=res.halved[1]))
    if getattr(res, "hardened_set", False):     # batch 16 N-4 (Keeper Rulebook p. 169)
        lines.append(render("b16n_hardened_set", lang, name=inv.name))
    elif getattr(res, "hardened", False):
        lines.append(render("b16n_hardened_typed", lang, name=inv.name))
    if res.states:                          # lane S1: the states the change set or removed
        from cocbot.pulp.states import change_lines
        states = tuple(s for s in res.states if s.kept or s.added == (s.key in final))
        lines += change_lines(states, lang, announced=True)
    elif res.zero_hit is not None:          # a hit on a hero at 0 that changes no state says so
        lines.append(render("s1_zero_nothing", lang, name=inv.name, loss=res.zero_hit))
    return lines


def reason_text(reason: str, lang: str) -> str:
    # History stores the generated English reason, including on older rolls.
    head, sep, rest = reason.partition(" · ")
    prefix = render("roll_footer", "en", id="")
    if sep and head.startswith(prefix) and head[len(prefix):].isdigit():
        return render("roll_footer", lang, id=head[len(prefix):]) + sep + rest
    for key in ("fx17d2_reason", "fx18x_npc_reason"):
        prefix = render(key, "en", id="")
        if reason.startswith(prefix) and reason[len(prefix):].isdigit():
            return render(key, lang, id=reason[len(prefix):])
    return reason


def result_text(res: QuickResult, lang: str, insanity_line: bool = True, *, final=None) -> str:
    if lang == "both":
        en, zh = ("\n".join(_lines(res, code, insanity_line, final)) for code in ("en", "zh"))
        lines = [en] if en == zh else [en, zh]
    else:
        lines = _lines(res, lang, insanity_line, final)
    return "\n".join(lines)


__all__ = ["result_text", "change_line", "escape_markdown", "sanity_loss", "wound"]
