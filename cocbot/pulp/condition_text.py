"""Condition labels, sheet status and wound mark changes for both rulesets."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence
import re

from cocbot.i18n import render
from cocbot.pulp.states import DEAD, DYING, KEYS, StateChange, UNCONSCIOUS_CON, state_name


def hp_tag(keys: Sequence[str], lang: str) -> str:
    """What the sheets and the Console show beside hit points ("" when nothing is held)."""
    return f" 🩸 {render('s1_sheet_states', lang, states=names_text(keys, lang))}" if keys else ""


def mark_sheet(embed, keys: Sequence[str], lang: str) -> None:
    """The sheet's Status field with the states beside HP (before MP)."""
    tag = hp_tag(keys, lang)
    if not tag:
        return
    for n, f in enumerate(embed.fields):
        if f.name == "Status" and " · **MP**" in (f.value or ""):
            embed.set_field_at(n, name=f.name, value=f.value.replace(" · **MP**", tag + " · **MP**", 1)[:1024],
                               inline=f.inline)
            return


def names_text(keys: Sequence[str], lang: str) -> str:
    """"Dying, Unconscious": each state once (the two Unconscious keys read the same)."""
    out: List[str] = []
    for k in keys:
        n = state_name(k, lang)
        if n not in out:
            out.append(n)
    return ", ".join(out)


def unfit_line(name: str, hp: Optional[int], keys: Sequence[str], lang: str) -> str:
    """The one public line for marks removed because they no longer fit (nothing rolled, spent or killed for them)."""
    if lang == "both":
        return render("fx_x_unfit", "en", name=name, hp=hp, states=names_text(keys, "en")) + "\n" + \
            render("fx_x_unfit", "zh", name=name, hp=hp, states=names_text(keys, "zh"))
    return render("fx_x_unfit", lang, name=name, hp=hp, states=names_text(keys, lang))


def condition_name(state_key: Optional[str], bot_key: Optional[str], label: str, lang: str) -> object:
    """A condition the bot set, named by its key in the reader's language (a dict of both languages for "both", so
    each language's line uses its own name). A recognized phobia or mania also shows its meaning."""
    if state_key in KEYS:
        return {c: state_name(state_key, c) for c in ("en", "zh")} if lang == "both" else state_name(state_key, lang)
    if bot_key in ("indefinite", "permanent", "temporary"):
        m = re.search(r"\d+", label or "")
        # A PDF status box gives no hours.
        code = "fx18k_temporary" if bot_key == "temporary" and not m else f"s2_cond_{bot_key}"
        if bot_key == "temporary" and m and m.group(0) == "1":
            code = "tr2_temporary_hour"
        params = {"hours": m.group(0)} if m else {}
        if lang == "both":
            return {c: render(code, c, **params) for c in ("en", "zh")}
        return render(code, lang, **params)
    if bot_key == "mythos_hardened":            # (cocbot.campaigns.hardened)
        return {c: render("b16n_cond_hardened", c) for c in ("en", "zh")} if lang == "both" else \
            render("b16n_cond_hardened", lang)
    from cocbot.pulp import amnesia             # talents suspended by Amnesia
    if bot_key == amnesia.KEY:
        rounds = amnesia.rounds_of(label)
        code, params = ("am_cond_crisis", {}) if rounds is None else ("am_cond_rounds", {"rounds": rounds})
        if lang == "both":
            return {c: render(code, c, **params) for c in ("en", "zh")}
        return render(code, lang, **params)
    from cocbot.campaigns.sanity_bouts import explained_condition
    return explained_condition(label, lang)


def condition_text(state_key: Optional[str], bot_key: Optional[str], label: str, lang: str) -> str:
    """condition_name as one string ("both": "Dying / 濒死")."""
    n = condition_name(state_key, bot_key, label, lang)
    if isinstance(n, dict):
        return n["en"] if n["en"] == n["zh"] else f"{n['en']} / {n['zh']}"
    return n


# --- words -----------------------------------------------------------------------------------------------------------

def change_lines(changes: Sequence[StateChange], lang: str, *, announced=False) -> List[str]:
    """What a post says about the states its change set or removed, one participant at a time (both languages: the
    English lines, then the Chinese)."""
    if lang == "both":
        return change_lines(changes, "en", announced=announced) + change_lines(changes, "zh", announced=announced)
    if any(getattr(c, "std", False) for c in changes):
        from cocbot.pulp import states_std
        return states_std.change_lines(changes, lang, announced=announced)
    lines: List[str] = []
    by_inv: Dict[int, List[StateChange]] = {}
    for c in changes:
        by_inv.setdefault(c.investigator_id, []).append(c)
    for group in by_inv.values():
        name = group[0].name
        added = [c.key for c in group if c.added and not c.restored]
        restored = [c.key for c in group if c.restored]
        removed = [c.key for c in group if not c.added and not c.kept and not c.reverted and not c.avoided
                   and not c.lifted]
        undone = [c.key for c in group if c.reverted]
        avoided = [c.key for c in group if c.avoided]
        if added:
            if not announced:
                lines.append(render("s1_marked", lang, name=name, states=names_text(added, lang)))
            if DYING in added:
                lines.append(render("s1_dying_hint", lang, name=name))
            if DEAD in added:
                lines.append(render("s1_dead_hint", lang))
                lines.append(render("sw_w_blaze", lang))        # the free final action (p. 69)
            if UNCONSCIOUS_CON in added:
                lines.append(render("s1_con_keeper", lang))
        if removed and not announced and not (DEAD in added and removed == [DYING]):
            lines.append(render("s1_cleared", lang, name=name, states=names_text(removed, lang)))
        if undone:
            lines.append(render("s1_cleared_revert", lang, name=name, states=names_text(undone, lang)))
        if avoided:
            lines.append(render("s1_cleared_avoid", lang, name=name, states=names_text(avoided, lang)))
        if restored:
            lines.append(render("s3_restored", lang, name=name, states=names_text(restored, lang)))
            if DYING in restored:
                lines.append(render("s1_dying_hint", lang, name=name))
        if any(c.kept for c in group):
            lines.append(render("s1_dead_stays", lang, name=name))
    return lines
