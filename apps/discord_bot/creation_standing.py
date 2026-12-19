"""Lane U1: where a player stands on the creation screens. Presentation only: every rule stays in the services.

* step_heading: "Step 3 of 6: Talents", from the step lists the code has (cocbot.occupations.service.STEPS for a
  standard investigator, pulp_creation_views.NAV_STEPS for a Pulp hero);
* balance: the balance block (cocbot.ui.creation_text.budget_line) for a screen's investigator, with the
  occupation's Credit Rating range;
* skill_values / relabel: a skill a player may spend on, listed with what they would roll first and its base;
* once / counted: a line carrying English-only data said once in both-languages mode, and a count of one in the
  singular.
"""
from __future__ import annotations

from typing import Callable, Dict, Mapping, Optional, Tuple

from cocbot.i18n import render
from cocbot.occupations.service import skill_bases
from cocbot.ui.creation_text import budget_line, skill_total_label
from cocbot.ui.pulp_text import data_lang

Value = Tuple[Optional[int], Optional[int]]          # (what the player would roll, base); None: unknown


def step_heading(step: str, lang: str, pulp: bool) -> str:
    """This step's name with its place among the investigator's steps."""
    if pulp:
        from apps.discord_bot.pulp_creation_views import NAV_STEPS as steps
    else:
        from cocbot.occupations.service import STEPS as steps
    code = f"u1_step_{step}"
    if step not in steps:
        return render(code, lang)
    return render("u1_step_of", lang, i=steps.index(step) + 1, n=len(steps),
                  step={"en": render(code, "en"), "zh": render(code, "zh")})


def archetype_name(inv) -> Optional[str]:
    from cocbot.pulp import data as pulp_data
    arch = pulp_data.archetype(inv.archetype_key) if inv.is_pulp and inv.archetype_key else None
    return arch.name if arch else None


def balance(r, check=None) -> str:
    """The balance block for the investigator of a screen (r: creation_views.R); "" before an occupation."""
    occ = r.svc.occupation_of(r.inv)
    if occ is None:
        return ""
    check = check if check is not None else r.svc.check_for(r.inv)
    return budget_line(check, r.lang, r.inv.is_pulp, archetype_name(r.inv),
                       credit_range=(occ.credit_min, occ.credit_max))


def skill_values(r, check=None, extra_bases: Optional[Mapping[str, Optional[int]]] = None
                 ) -> Callable[[str], Value]:
    """key -> (value now, base): base plus every kind of points, else what the sheet holds. A key with no base of
    its own (a specialization named and not saved yet) takes its family's."""
    from cocbot import specializations as specs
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
    for option in select.options:
        total, base = value(option.value)
        option.label = skill_total_label(names.get(option.value, option.value), total, base, lang)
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


__all__ = ["archetype_name", "balance", "counted", "each", "joined", "once", "relabel", "skill_values", "step_heading"]
