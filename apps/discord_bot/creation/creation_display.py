"""Where a player stands on the creation screens. Presentation only: every rule stays in the services.

* step_heading: "Step 3 of 6: Talents", from the step lists the code has (cocbot.occupations.service.STEPS for a
  standard investigator, pulp_creation_views.NAV_STEPS for a Pulp hero);
* balance: the balance block (cocbot.ui.creation_text.budget_line) for a screen's investigator, with the
  occupation's Credit Rating range and the Credit Rating the sheet has now;
* fit: whole lines into the room a screen has, counting what does not fit;
* page_buttons: the arrows of a step's menu that has more than one page;
* skill_values / relabel: a skill a player may spend on, listed with what they would roll first and its base;
* once / counted: a line carrying English-only data said once in both-languages mode, and a count of one in the
  singular.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import discord

from engine.text import limits
from engine.text.i18n import label, render
from cocbot.characters.skill_bases import skill_bases
from cocbot.ui.creation_text import budget_line, occupation_title, skill_total_labels
from cocbot.ui.talent_text import talent_display
from cocbot.characters import experience as xp, sheet_values as sr
from engine.text.post_text import data_lang
from cocbot.pulp import data as pulp_data
from cocbot.characters.sheet_values import credit_rating
from cocbot import specializations as specs

EMBED_ROOM = 5900                       # Discord allows 6000 characters in one embed
PANEL_FIELDS = 3                        # fields the skills list may run on into

Value = Tuple[Optional[int], Optional[int]]          # (what the player would roll, base); None: unknown


def page_buttons(view, lang: str, page: int, pages: int, to_page: Callable, row: int = 3) -> None:
    """"◀ Page" and "Page ▶" on ``row`` when a step's menu has more than one page; ``to_page(n)`` gives the
    callback that draws page n. Ends are disabled."""
    if pages < 2:
        return
    for code, to in (("btn_prev_page", page - 1), ("btn_next_page", page + 1)):
        b = discord.ui.Button(label=label(code, lang, limits.BUTTON_LABEL), row=row, style=discord.ButtonStyle.secondary,
                              disabled=not 0 <= to < pages)
        b.callback = to_page(to)  # type: ignore[assignment]
        view.add_item(b)


def step_heading(step: str, lang: str, pulp: bool, age: bool = True) -> str:
    """This step's name with its place among the investigator's steps. age False: the campaign has the
    Age step switched off, so it is not counted."""
    if pulp:
        from apps.discord_bot.creation.pulp_creation_views import NAV_STEPS as steps
    else:
        from cocbot.occupations.service import STEPS as steps
        steps = tuple(s for s in steps if age or s != "age")
    code = f"u1_step_{step}"
    if step not in steps:
        return render(code, lang)
    return render("u1_step_of", lang, i=steps.index(step) + 1, n=len(steps),
                  step={"en": render(code, "en"), "zh": render(code, "zh")})


def archetype_name(inv) -> Optional[str]:
    arch = pulp_data.archetype(inv.archetype_key) if inv.is_pulp and inv.archetype_key else None
    return arch.name if arch else None


def balance(r, check=None, *, money=None) -> str:
    """The balance block for the investigator of a screen (r: creation_views.StepContext); "" before an occupation. The one
    call every creation screen that shows the balance makes: the occupation's Credit Rating range, and the Credit
    Rating the sheet has now (also a value typed on the sheet by hand) with the money for it, once."""
    occ = r.svc.occupation_of(r.inv)
    if occ is None:
        return ""
    check = check if check is not None else r.svc.check_for(r.inv)
    return budget_line(check, r.lang, r.inv.is_pulp, archetype_name(r.inv),
                       credit_range=(occ.credit_min, occ.credit_max), credit=credit_rating(r.svc.conn, r.inv),
                       money=money)


def summary_lines(r, check) -> List[str]:
    """The investigator in a few lines: name and occupation, archetype and talents (Pulp), package, and the
    balance block (the budgets, Credit Rating and saved cash and assets where entered)."""
    occ = r.svc.occupation_of(r.inv)
    # Show the Bio title alongside the occupation used for the rules.
    lines = [r.t("u5_sum_name", name=r.inv.name, occupation=occupation_title(r.svc.conn, r.inv, r.lang) or "—")]
    if r.inv.is_pulp:
        from apps.discord_bot.creation.pulp_steps import creation_talents
        arch = pulp_data.archetype(r.inv.archetype_key) if r.inv.archetype_key else None
        arch_text = (f"{arch.name} ({r.inv.core_characteristic})" if arch and r.inv.core_characteristic
                     else arch.name if arch else "—")
        held = {str(k): k for k in r.inv.talents}
        talents = ", ".join(talent_display(held.get(k, k)) for k in creation_talents(r.svc.conn, r.inv.id)) or "—"
        lines.append(r.t("u5_sum_hero", arch=arch_text, talents=talents))
    t = xp.taken(r.svc.conn, r.inv)
    if t is not None:
        lines.append(r.t("u5_sum_package", package=t.label))
    block = balance(r, check, money=sr.load(r.svc.conn, r.inv.id))
    if block:
        lines.append(block)
    return lines


def fit(lines: Sequence[str], limits: Sequence[int], total: int, more: Optional[str] = None
        ) -> Tuple[List[str], int]:
    """Whole lines, in order, into blocks no longer than ``limits`` (one block per limit) and ``total`` together:
    (the blocks, how many lines did not fit). With ``more`` (a text with {n}), room for it is kept and it ends
    the last block when lines are left out. A blank line does not start a block."""
    blocks: List[List[str]] = []
    rest = list(lines)
    left = total
    note = len(more.format(n=len(rest))) + 1 if more else 0
    for limit in limits:
        while rest and not rest[0].strip() and blocks:
            rest.pop(0)
        room = min(limit, left) - note
        block: List[str] = []
        used = 0
        while rest and used + len(rest[0]) + (1 if block else 0) <= room:
            used += len(rest[0]) + (1 if block else 0)
            block.append(rest.pop(0))
        if not block:
            break
        blocks.append(block)
        left -= used
        if not rest:
            break
    while rest and not rest[0].strip():
        rest.pop(0)
    if rest and more:
        if blocks:
            blocks[-1].append(more.format(n=len(rest)))
        else:
            blocks = [[more.format(n=len(rest))]]
    return ["\n".join(b) for b in blocks], len(rest)


def skill_values(r, check=None, extra_bases: Optional[Mapping[str, Optional[int]]] = None
                 ) -> Callable[[str], Value]:
    """key -> (value now, base): base plus every kind of points, else what the sheet holds. A key with no base of
    its own (a specialization named and not saved yet) takes its family's."""
    bases = dict(skill_bases(r.svc.conn, r.inv))
    bases.update(extra_bases or {})
    if check is None and r.svc.occupation_of(r.inv) is not None:
        check = r.svc.check_for(r.inv)
    totals: Dict[str, int] = {row.key: row.total for row in check.rows} if check is not None else {}

    def value(key: str) -> Value:
        base = bases.get(key)
        if base is None and specs.family_of(key):
            base = bases.get(specs.family_of(key))
        if base is None:
            return None, None
        if key in totals:
            return totals[key], base
        return int(r.inv.skills.get(key, base)), base
    return value


def relabel(select, names: Mapping[str, str], value: Callable[[str], Value], lang: str) -> None:
    """A skill menu's options read "Listen 60 (base 20)"; the base is no longer repeated under them."""
    shown = skill_total_labels([(names.get(option.value, option.value), *value(option.value))
                                for option in select.options], lang)
    for option, text in zip(select.options, shown):
        option.label = text
        option.description = None


def once(code: str, lang: str, names=None, **params) -> str:
    """A line carrying English-only data (archetype and talent names): in both-languages mode said once, in
    English, instead of the same data twice."""
    return render(code, data_lang(lang), names, **params)


def each(code: str, **params) -> Dict[str, str]:
    """A part already said in each language, for use inside another line: in both-languages mode each language
    then takes its own (a part rendered in "both" and put into a line would be said twice, mixed)."""
    return {"en": render(code, "en", **params), "zh": render(code, "zh", **params)}


def joined(sep_code: str, items) -> Dict[str, str]:
    """Items joined with a word ("DEX or APP"), in each language (see each)."""
    return {lang: render(sep_code, lang).join(items) for lang in ("en", "zh")}


_SINGULAR = {"pc_tal_setting": "u1_tal_setting_1", "pc_random_none": "u1_random_none_1"}


def counted(code: str, n: int) -> str:
    """The singular form of a talent-count message when the count is one."""
    return _SINGULAR.get(code, code) if n == 1 else code


__all__ = ["archetype_name", "balance", "counted", "each", "fit", "joined", "once", "page_buttons", "relabel", "skill_values",
           "step_heading", "EMBED_ROOM", "PANEL_FIELDS"]
