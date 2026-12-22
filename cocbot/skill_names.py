from __future__ import annotations

import re
import dataclasses

from cocbot.campaigns.checks import CheckPlan
from cocbot.specializations import names_for
from cocbot.db.repo_skill_defs import skill_display_names


def specialization_title(conn, plan: CheckPlan, lang: str, pending=()) -> CheckPlan:
    """A specialization's check is titled with its name in the viewer's language, whatever language it
    was typed in (cocbot.specializations.spec_name)."""
    key = plan.target.key
    name = names_for(conn, [key], lang, pending=pending or (), investigator=plan.target.investigator).get(key) if key else None
    if name is None:
        return plan
    return dataclasses.replace(plan, target=dataclasses.replace(plan.target, label=name))


def skill_name(conn, key: str, lang: str) -> str:
    """The skill's name in the viewer's language (a specialization with its family), without the roll's "(base)"."""
    out = []
    for code in (("en", "zh") if lang == "both" else ("zh" if lang == "zh" else "en",)):
        names = skill_display_names(conn, [key], code)
        names.update(names_for(conn, [key], code))
        name = names.get(key, key)
        if code == "en":                # "Language(Own)" as the sheet's "Language (Own)"
            name = re.sub(r"(?<=\w)\(", " (", name)
        out.append(name)
    return " · ".join(dict.fromkeys(out))
